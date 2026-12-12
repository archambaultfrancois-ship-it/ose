"""Statically inspect callback declarations without loading handler code."""
import ast
import re
import unicodedata
from ose.names import code_identifier


_C_LIKE_TOKENS = re.compile(r'''//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\\n])' ''', re.X)
_C_CALLBACKS = r'\b(?:const\s+)?ComponentCallbacks\s+component_callbacks\s*=\s*\{([^}]*)\}'
HANDLER_SUFFIXES = {'python': '.py', 'c': '.c', 'rust': '.rs', 'java': '.java', 'ada': '.adb'}


def declared_callbacks(language, text):
    """Return callback names, or None when this source cannot be checked."""
    if language == 'python':
        try:
            nodes = ast.parse(text).body
        except (SyntaxError, RecursionError):
            return None
        names = set()
        for node in nodes:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.add(node.name)
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                if any(alias.name == '*' for alias in node.names):
                    return None
                names.update(alias.asname or alias.name.split('.')[0] for alias in node.names)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                if isinstance(node.value, (ast.Name, ast.Attribute, ast.Lambda, ast.Call)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    names.update(target.id for target in targets if isinstance(target, ast.Name))
        return names
    if language == 'ada':
        code = re.sub(r'--[^\n]*|"(?:[^"\n]|"")*"', ' ', text)
        return set(re.findall(r'\bprocedure\s+(on_\w+)\s*\([^)]*\)\s+is\b', code.lower()))
    code = _C_LIKE_TOKENS.sub(' ', text)
    if language == 'c':
        callbacks = re.search(_C_CALLBACKS, code)
        if callbacks is None:
            return None
        entries = callbacks[1].strip()
        if entries and entries.rstrip(' ,') != '0' and not entries.startswith('.'):
            return None  # Positional initializers need the generated struct layout.
        return {name for name, value in re.findall(r'\.(on_\w+)\s*=\s*([^,]+)', entries)
                if value.strip() not in ('0', 'NULL', 'nullptr')}
    if language == 'rust':
        return set(re.findall(r'\bfn\s+(on_\w+)\s*\(', code))
    if language == 'java':
        return set(re.findall(r'\bvoid\s+(on_\w+)\s*\([^;{}]*\)\s*(?:throws\b[^;{}]+)?\{', code))
    return None


def inspect_handler(project, path, language):
    key = project.key(path)
    document = project.documents.get(key)
    if document and document.deleted:
        return False, None
    if document and document.active and document.role == 'handler' and document.dirty:
        return True, declared_callbacks(language, document.text)
    if not path.is_file():
        return False, None
    with path.open('rb') as source:
        data = source.read(project.max_document_bytes + 1)
    if len(data) > project.max_document_bytes:
        return True, None
    try:
        text = data.decode('utf-8')
    except UnicodeError:
        return True, None
    return True, declared_callbacks(language, text)


def callback_name(name):
    return (isinstance(name, str) and name.startswith('on_') and len(name) > 3
            and name.isidentifier() and unicodedata.normalize('NFKC', name) == name)


def with_python_callback_stubs(text, names):
    newline = '\r\n' if '\r\n' in text else '\n'
    separator = newline * 2
    prefix = text + (separator if text.endswith(('\n', '\r')) else newline + separator) if text else ''
    methods = separator.join(f'def {name}(ctx, input):{newline}'
                             f'    ctx.log("WARNING", "{name} is not implemented", logger="ose.callbacks"){newline}'
                             for name in names)
    return prefix + methods


def _mask(pattern, text):
    return pattern.sub(lambda match: re.sub(r'[^\r\n]', ' ', match[0]), text)


def _insert_methods(text, code, opening, methods):
    depth = 1
    for match in re.finditer(r'[{}]', code[opening.end():]):
        depth += 1 if match[0] == '{' else -1
        if depth == 0:
            end = opening.end() + match.start()
            return _insert_before(text, end, methods)
    raise ValueError('Could not locate the end of the handler block')


def _insert_before(text, end, methods):
    newline = '\r\n' if '\r\n' in text else '\n'
    start = text.rfind('\n', 0, end) + 1
    if not text[start:end].strip():
        end = start
    prefix = '' if end == 0 or text[end - 1] == '\n' else newline
    insertion = prefix + newline.join(methods).replace('\n', newline) + newline
    return text[:end] + insertion + text[end:]


def _c_stubs(text, names):
    code = _mask(_C_LIKE_TOKENS, text)
    table = re.search(_C_CALLBACKS, code)
    entries = table[1].strip()
    start, end = table.span(1)
    replacements = []
    methods = []
    new_entries = []
    for name in names:
        entry = re.search(r'\.' + name + r'\s*=\s*(0|NULL|nullptr)\b', table[1])
        if entry:
            replacements.append((entry.start(1), entry.end(1), name))
        else:
            new_entries.append(f'.{name} = {name}')
        if not re.search(r'\b' + name + r'\s*\([^;{}]*\)\s*\{', code):
            methods.append(f'static int {name}(OseContext *ctx, const Input_{name[3:]} *input) {{\n'
                           f'    (void)input;\n    return ose_logf(ctx, OSE_LOG_WARNING, "ose.callbacks", "{name} is not implemented");\n}}\n')
    initializer = text[start:end]
    for first, last, name in sorted(replacements, reverse=True):
        initializer = initializer[:first] + name + initializer[last:]
    if new_entries:
        if not entries or entries.rstrip(' ,') == '0':
            zero = re.search(r'\b0\b\s*,?', table[1])
            if zero:
                initializer = initializer[:zero.start()] + initializer[zero.end():]
            initializer = ' ' + ', '.join(new_entries) + ' ' + initializer
        else:
            separator = '' if entries.endswith(',') else ','
            initializer = initializer + separator + ' ' + ', '.join(new_entries) + ' '
    updated = text[:start] + initializer + text[end:]
    return _insert_before(updated, table.start(), methods) if methods else updated


def callback_stub_sources(text, language, names, component, identity=None, spec=None):
    if not isinstance(names, list) or not names or not all(callback_name(name) for name in names):
        raise ValueError('Choose valid callback names')
    declared = declared_callbacks(language, text)
    if declared is None:
        raise ValueError('Could not locate callback declarations in this handler')
    missing = [name for name in dict.fromkeys(names) if (name.lower() if language == 'ada' else name) not in declared]
    if not missing:
        raise ValueError('The requested callbacks are already defined')
    if language == 'python':
        return with_python_callback_stubs(text, missing), spec
    if not all(name.isascii() for name in missing) or not isinstance(component, str):
        raise ValueError('Choose valid native callback names')
    api_name = code_identifier(component)
    if not api_name.isascii() or not api_name.isidentifier():
        raise ValueError('Choose a valid component name')
    if language == 'c':
        return _c_stubs(text, missing), spec
    if language == 'rust':
        code = _mask(_C_LIKE_TOKENS, text)
        opening = re.search(r'\bimpl\s+(?:\w+::)*Callbacks\s+for\s+Handler\s*\{', code)
        if opening is None:
            raise ValueError('Could not identify the Rust Callbacks implementation')
        methods = [f'    fn {name}(&mut self, ctx: &mut crate::container::Context, '
                   f'_input: &crate::container::Input_{name[3:]}) -> crate::container::Result {{\n'
                   f'        ctx.logf(sdl_ose_component::LogLevel::Warning, "ose.callbacks", '
                   f'format_args!("{name} is not implemented"))\n    }}\n' for name in missing]
        return _insert_methods(text, code, opening, methods), spec
    if not isinstance(identity, str) or not re.fullmatch(r'[A-Za-z]\w*(?:\.[A-Za-z]\w*)*', identity, flags=re.ASCII):
        raise ValueError('Choose the handler class or unit')
    simple = identity.rsplit('.', 1)[-1]
    if language == 'java':
        code = _mask(_C_LIKE_TOKENS, text)
        opening = re.search(r'\bclass\s+' + simple + r'\b[^{};]*\{', code)
        if opening is None:
            raise ValueError('Could not identify the Java handler class')
        methods = [f'    @Override public void {name}(org.sdlose.generated.{api_name}.API.Context ctx, '
                   f'org.sdlose.InputProtocol.Reference input) throws Exception {{\n'
                   f'        ctx.logf(org.sdlose.Component.LogLevel.WARNING, "ose.callbacks", "{name} is not implemented");\n    }}\n'
                   for name in missing]
        return _insert_methods(text, code, opening, methods), spec
    if language == 'ada' and spec is not None:
        api = 'Ose_' + api_name
        ada_tokens = re.compile(r'--[^\n]*|"(?:[^"\n]|"")*"')
        body_code, spec_code = _mask(ada_tokens, text), _mask(ada_tokens, spec)
        ending = r'\bend\s+(?:' + re.escape(identity) + '|' + simple + r')\s*;\s*$'
        body_end = re.search(ending, body_code, flags=re.I)
        spec_end = re.search(ending, spec_code, flags=re.I)
        handler = re.search(r'\btype\s+(\w+)\s+is\s+new\s+' + api + r'\.Handler\b', spec_code, flags=re.I)
        if not body_end or not spec_end or not handler:
            raise ValueError('Could not identify the Ada handler package')
        bodies, declarations = [], []
        for name in missing:
            declaration = re.search(r'(\b(?:overriding\s+)?procedure\s+' + name + r'\s*\([^)]*\))\s*;', spec_code, flags=re.I)
            if declaration:
                signature = '   ' + spec[declaration.start(1):declaration.end(1)].replace('\r\n', '\n')
            else:
                signature = (f'   overriding procedure {name} '
                             f'(Self : in out {handler[1]}; Ctx : in out {api}.Context; Input : {api}.Input_{name[3:]})')
                declarations.append(signature + ';')
            bodies.append(f'{signature} is\n   begin\n'
                          f'      Ose_Component.Log (Ose_Component.Warning, "ose.callbacks", "{name} is not implemented");\n'
                          f'   end {name};\n')
        body = _insert_before(text, body_end.start(), bodies)
        if not re.search(r'\bwith\s+[^;]*\bOse_Component\s*[,;]', body_code, flags=re.I):
            newline = '\r\n' if '\r\n' in text else '\n'
            body = 'with Ose_Component;' + newline + body
        return body, _insert_before(spec, spec_end.start(), declarations) if declarations else spec
    raise ValueError('Could not prepare a callback for this handler')
