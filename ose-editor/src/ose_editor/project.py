"""Revisioned source project, shared commands, external-change checks and save journal."""
import base64
from copy import deepcopy
from dataclasses import dataclass
from decimal import Decimal
import difflib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile
import threading

from .json_source import JsonSource, dump, loads, web
from .sdl_source import SdlSource
from .diagnostics import source_diagnostic


class Conflict(ValueError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic_write(path, data, mode=0o600):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.ose-editor-write-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@dataclass
class Document:
    path: Path
    text: str
    baseline: bytes | None
    role: str
    active: bool = True
    created: bool = False
    deleted: bool = False

    @property
    def dirty(self):
        return self.baseline != self.text.encode('utf-8')

    @property
    def format(self):
        if self.role == 'handler':
            return 'text'
        name = self.path.name
        return 'sdl' if name.endswith('.sdl') else 'yaml' if name.endswith(('.yaml', '.yml')) else 'xsd' if name.endswith('.xsd') else 'json'

    def parsed(self):
        if self.role == 'handler':
            return None
        if self.format == 'json':
            return JsonSource(self.text)
        if self.format == 'sdl':
            return SdlSource(self.text)
        from .formats import DescriptorSource
        return DescriptorSource(self.text, self.format)


class Project:
    max_document_bytes = 4 * 1024 * 1024

    def __init__(self, root, model='model.json', deployments=(), source_roots=(), create=False):
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError('Project root must be an existing directory')
        self.roots = [self.root, *(Path(p).expanduser().resolve() for p in source_roots)]
        self.state = self.root / '.ose-editor'
        if self.state.is_symlink():
            raise ValueError('Editor state directory cannot be a symlink')
        self.state.mkdir(mode=0o700, exist_ok=True)
        self.lock = (self.state / 'writer.lock').open('a+')
        try:
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.lock.close()
            raise Conflict('This project already has an editor writer') from None
        self.mutex = threading.RLock()
        try:
            self._open(model, deployments, create)
        except BaseException:
            self.close()
            raise

    def _open(self, model, deployments, create):
        self.documents = {}
        self.revision = secrets.token_hex(8)
        self.saved_revision = self.revision
        self.history, self.redo_history, self.prepared = [], [], {}
        self.last_valid = {}
        self.last_validation = None
        self.recovery_warning = None
        self.workspace = {'version': 1, 'positions': {}, 'groups': {}, 'views': {}, 'pinned': [], 'ids': {}, 'deployments': []}
        workspace = self.state / 'workspace.json'
        if workspace.is_file():
            try:
                data = json.loads(workspace.read_text())
                if data.get('version') == 1:
                    self.workspace.update(data)
            except (ValueError, OSError):
                pass
        self.workspace_baseline = deepcopy(self.workspace)
        self.recovery = self._read_recovery()
        self.model = self.load(self.resolve(model), 'model', create=create)
        self.root_model = self.model
        candidates = list(deployments)
        if not candidates:
            # Remembered files may have been removed by a source refactoring.
            candidates = [path for path in self.workspace.get('deployments', []) if self.resolve(path).exists()]
            if not candidates:
                candidates = [p.name for p in sorted(self.root.glob('*deployment*.json'))]
        if not candidates and create:
            candidates = ['deployment.json']
        self.deployments = []
        for path in candidates:
            self.deployments.append(self.load(self.resolve(path), 'deployment', create=create))
        self.workspace['deployments'] = self.deployments[:]
        self.selected_deployment = self.workspace.get('selected_deployment') if self.workspace.get('selected_deployment') in self.deployments else self.deployments[0] if self.deployments else None
        self.workspace['selected_deployment'] = self.selected_deployment
        self.discover()
        for key in self.workspace.get('starter_sources', []):
            path = self.resolve(key)
            if path.is_file():
                self.load(path, 'handler')
        initial = [self.model, *self.deployments]
        self.initial_draft = ({key: self.documents[key].text for key in initial}
                              if create and self.deployments and set(self.documents) == set(initial)
                              and all(self.documents[key].baseline is None for key in initial) else {})
        self.draft_recovery = self._read_draft()

    def can_initialize(self):
        return (bool(self.initial_draft) and self.model == self.root_model and not (self.recovery or self.draft_recovery)
                and {key: doc.text for key, doc in self.documents.items() if doc.active} == self.initial_draft
                and all(self.documents[key].baseline is None for key in self.initial_draft))

    def close(self):
        if not self.lock.closed:
            fcntl.flock(self.lock, fcntl.LOCK_UN)
            self.lock.close()

    def resolve(self, path):
        candidate = Path(path)
        result = (self.root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
        if not any(result == root or root in result.parents for root in self.roots):
            raise ValueError('Path is outside the configured source roots: ' + str(path))
        if self.state == result or self.state in result.parents:
            raise ValueError('Editor state is not an application source')
        return result

    def key(self, path):
        for index, root in enumerate(self.roots):
            if path == root or root in path.parents:
                return ('' if index == 0 else f'@{index}/') + path.relative_to(root).as_posix()
        raise ValueError('Unregistered source root')

    def load(self, path, role, create=False, text=None):
        key = self.key(path)
        if key in self.documents and not self.documents[key].active and self.documents[key].baseline is None and text is not None:
            self.documents[key].text = text
        if key not in self.documents:
            if path.exists():
                if not path.is_file() or path.stat().st_size > self.max_document_bytes:
                    raise ValueError('Source is not a regular file within the size limit: ' + key)
                data = path.read_bytes()
                self.documents[key] = Document(path, data.decode('utf-8'), data, role)
            elif create:
                initial = {'version': 2, 'schemas': 'schemas', 'components': {}, 'subscriptions': []} if role == 'model' else {'version': 1, 'components': {}} if role == 'deployment' else None
                self.documents[key] = Document(path, text if text is not None else json.dumps(initial, indent=2) + '\n' if initial else '', None, role, created=True)
            else:
                raise ValueError('Source file does not exist: ' + key)
        self.documents[key].active = True
        return key

    def discover(self):
        from .subsystems import discover
        discover(self)

    def check_revision(self, revision):
        if revision != self.revision:
            raise Conflict('Project changed in another view; reload before applying this operation')
        if self.recovery:
            raise Conflict('An interrupted save must be recovered before editing')
        if self.draft_recovery:
            raise Conflict('Restore or discard the recovered unsaved draft before editing')

    def snapshot(self):
        return {'documents': {key: doc.text for key, doc in self.documents.items() if doc.active},
                'workspace': deepcopy(self.workspace), 'deployments': self.deployments[:], 'selected': self.selected_deployment}

    def restore(self, snapshot):
        for key, doc in self.documents.items():
            doc.active = key in snapshot['documents']
            doc.deleted = not doc.active and doc.created and doc.baseline is not None
            if doc.active:
                doc.text = snapshot['documents'][key]
        self.workspace = deepcopy(snapshot['workspace'])
        self.deployments = snapshot['deployments'][:]
        self.selected_deployment = snapshot['selected']

    def change(self):
        self.revision = secrets.token_hex(8)
        self.prepared.clear()
        self.discover()

    def prepare(self, command, revision):
        with self.mutex:
            self.check_revision(revision)
            before = self.snapshot()
            try:
                action = command['action']
                result = self.execute(command)
                created_handler = result if action == 'create_python_handler' else None
                after = self.snapshot()
                changes = []
                previous = {} if action == 'initialize_project' else before['documents']
                history_before = before
                if created_handler and created_handler in previous:
                    # The handler disappeared on disk before this explicit creation.
                    previous = dict(previous)
                    del previous[created_handler]
                    history_before = {**before, 'documents': previous}
                for key in sorted(set(previous) | set(after['documents'])):
                    old, new = previous.get(key, ''), after['documents'].get(key, '')
                    if old != new:
                        changes.append({'file': key, 'diff': ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), fromfile=key, tofile=key)),
                                        'identity_changes': self.identity_changes(key, old, new)})
                handlers = self.handlers()
                token = secrets.token_hex(16)
                self.prepared[token] = (self.revision, history_before, after, created_handler)
                # Bound previews from abandoned tabs.
                if len(self.prepared) > 32:
                    self.prepared.pop(next(iter(self.prepared)))
                return {'id': token, 'revision': self.revision, 'changes': changes,
                        'handlers_to_review': handlers if command.get('action', '').startswith(('rename', 'sdl', 'remove', 'configure_', 'duplicate_port', 'extract_')) else [],
                        'external_consumers': 'Unregistered external consumers are not assessed.'}
            finally:
                self.restore(before)
                self.discover()

    def apply(self, token, revision):
        with self.mutex:
            self.check_revision(revision)
            base, before, after, created_handler = self.prepared[token]
            if base != self.revision:
                raise Conflict('The prepared operation is stale')
            if created_handler:
                doc = self.documents[created_handler]
                if self.resolve(doc.path).exists():
                    raise Conflict('The handler already exists; validate again to add any missing callbacks')
                doc.baseline = None
                doc.created = True
            self.history.append((before, after))
            self.history = self.history[-100:]
            self.redo_history.clear()
            self.restore(after)
            self.change()
            self.persist_draft()
            return self.projection()

    def undo(self, revision, redo=False):
        with self.mutex:
            self.check_revision(revision)
            source, target = (self.redo_history, self.history) if redo else (self.history, self.redo_history)
            if not source:
                raise ValueError('No operation to ' + ('redo' if redo else 'undo'))
            before, after = source.pop()
            self.restore(after if redo else before)
            target.append((before, after))
            self.change()
            self.persist_draft()
            return self.projection()

    def document(self, key):
        if key not in self.documents or not self.documents[key].active:
            raise ValueError('Unknown source document')
        self.resolve(self.documents[key].path)
        return self.documents[key]

    def reserved(self, path):
        key = self.key(path)
        return path.exists() or key in self.documents and (self.documents[key].active or self.documents[key].baseline is not None)

    def json_set(self, key, path, value=None, literal=None, remove=False):
        doc = self.document(key)
        parsed = doc.parsed()
        doc.text = parsed.delete(path) if remove else parsed.set(path, literal if literal is not None else dump(value))

    def execute(self, command):
        model_key = command.get('model', self.model)
        if model_key == self.model:
            return self._execute(command)
        if model_key not in self.model_contexts:
            raise ValueError('Choose a loaded model before editing its definition')
        original = self.model, self.deployments, self.selected_deployment, self.workspace
        context = self.model_contexts[model_key]
        workspace = self.workspace.setdefault('models', {}).setdefault(model_key, {
            'positions': {}, 'groups': {}, 'views': {}, 'pinned': []})
        try:
            self.model, self.deployments = model_key, context['deployments'][:]
            self.selected_deployment = workspace.get('selected_deployment') or (self.deployments[0] if self.deployments else None)
            self.workspace = workspace
            return self._execute(command)
        finally:
            self.model, self.deployments, self.selected_deployment, self.workspace = original
            self.discover()

    def _execute(self, command):
        action = command['action']
        if action in ('configure_input', 'configure_output', 'configure_activation', 'duplicate_port', 'remove_port', 'add_component', 'remove_component', 'connect', 'duplicate_subscription', 'set_reception', 'rename'):
            self.application_model()
        if action == 'initialize_project':
            from .starter import initialize
            initialize(self, command)
        elif action in ('instantiate_subsystem', 'create_subsystem', 'remove_subsystem', 'expose_subsystem_port', 'extract_subsystem'):
            from .subsystems import execute
            execute(self, command)
        elif action == 'source':
            doc = self.document(command['file'])
            text = command['text']
            if len(text.encode()) > self.max_document_bytes:
                raise ValueError('Source exceeds the document limit')
            doc.text = text
        elif action == 'create_python_handler':
            from ose.modeling.activation import component_inputs
            from .handler_callbacks import callback_stub_sources
            from .subsystems import handler_path

            deployment = command['deployment']
            if deployment not in self.deployments:
                raise ValueError('Choose a deployment for this model')
            model_components = json.loads(self.document(self.model).text)['components']
            executions = loads(self.document(deployment).text)['components']
            name = command['component']
            container = executions[name].get('container', {})
            path = handler_path(self, self.model, deployment, container.get('handler'))
            if container.get('language') != 'python' or path is None or path.suffix != '.py':
                raise ValueError('Choose a component with a configured Python handler path')
            if path.exists():
                raise Conflict('The handler already exists; validate again to add any missing callbacks')
            key = self.key(path)
            known = self.documents.get(key)
            if known and (known.role != 'handler' or known.deleted or (known.active and known.dirty)):
                raise Conflict('The editor already has changes for this path')
            callbacks = []
            for component, execution in executions.items():
                other = execution.get('container', {})
                if other.get('language') != 'python' or component not in model_components:
                    continue
                try:
                    other_path = handler_path(self, self.model, deployment, other.get('handler'))
                except ValueError:
                    continue
                if other_path == path:
                    callbacks.extend('on_' + port for port, desc in component_inputs(model_components[component]).items()
                                     if desc.mode == 'push')
            text, _ = callback_stub_sources('', 'python', callbacks, name)
            if len(text.encode()) > self.max_document_bytes:
                raise ValueError('Source exceeds the document limit')
            self.load(path, 'handler', create=True, text=text)
            self.documents[key].text = text
            return key
        elif action == 'stub_callbacks':
            from .handler_callbacks import HANDLER_SUFFIXES, callback_stub_sources
            doc = self.document(command['file'])
            language = command.get('language')
            if not isinstance(language, str) or HANDLER_SUFFIXES.get(language) != doc.path.suffix.lower():
                raise ValueError('Choose a supported handler file')
            spec = self.document(self.key(self.resolve(doc.path.with_suffix('.ads')))) if language == 'ada' else None
            documents = [doc, spec] if spec is not None else [doc]
            for source in documents:
                if source.role != 'handler':
                    raise ValueError('Choose editable handler source files')
                disk = None
                if source.path.is_file():
                    with source.path.open('rb') as stream:
                        disk = stream.read(self.max_document_bytes + 1)
                if disk != source.baseline:
                    raise Conflict('The handler changed on disk; reopen the project before adding callbacks')
            body, declaration = callback_stub_sources(doc.text, language, command.get('callbacks'), command.get('component'),
                                                      command.get('identity'), spec.text if spec else None)
            for source, text in zip(documents, (body, declaration)):
                if len(text.encode()) > self.max_document_bytes:
                    raise ValueError('Source exceeds the document limit')
                source.text = text
        elif action in ('set', 'delete', 'rename_key'):
            doc = self.document(command['file'])
            parsed = doc.parsed()
            if parsed is None:
                raise ValueError('Edit handler code in Sources')
            path = command.get('path', [])
            if action == 'rename_key':
                doc.text = parsed.rename(path, command['name'])
            else:
                doc.text = parsed.delete(path) if action == 'delete' else parsed.set(path, command['literal'])
        elif action in ('sdl_edit', 'sdl_add', 'sdl_delete', 'sdl_stabilize_ids'):
            doc = self.document(command['file'])
            parsed = doc.parsed()
            if not isinstance(parsed, SdlSource):
                raise ValueError('This command requires textual SDL')
            path = command.get('path', '')
            if action == 'sdl_stabilize_ids':
                doc.text = parsed.patches([(node['properties']['id']['start'], node['properties']['id']['end'], str(node['effective_id']) + ': ')
                                           for node in parsed.index.values() if node['kind'] == 'field' and not node['properties']['id']['value']])
            elif action == 'sdl_edit':
                doc.text = parsed.edit(path, command['property'], command['value'])
            elif action == 'sdl_add':
                doc.text = parsed.add(path, command['kind'], command['name'], command.get('value', ''))
            else:
                doc.text = parsed.delete(path)
        elif action == 'comment':
            doc = self.document(command['file'])
            parsed = SdlSource(doc.text)
            item = parsed.comments()[int(command['index'])]
            value = command['value']
            if not (value.startswith('//') and '\n' not in value or value.startswith('/*') and value.endswith('*/') and '*/' not in value[2:-2]):
                raise ValueError('Use a complete SDL comment')
            doc.text = parsed.patches([(item['start'], item['end'], value)])
        elif action == 'rename':
            self.rename(command)
        elif action in ('configure_output', 'configure_activation', 'duplicate_port', 'remove_port'):
            from ose_editor.component_commands import execute
            execute(self, command)
        elif action == 'configure_input':
            from ose.modeling.activation import component_inputs, activation_graph
            from ose_editor.component_commands import validate
            model = json.loads(self.document(self.model).text)
            name, port, description = command['component'], command['port'], command['description']
            if name not in model['components'] or not isinstance(port, str) or not port or '.' in port:
                raise ValueError('Choose an existing component and a nonempty input name without dots')
            if not isinstance(description, dict):
                raise ValueError('Input description must be an object')
            if description.get('kind') == 'timer' and any(sub['to'] == name + '.' + port for sub in model['subscriptions']):
                raise ValueError('Disconnect incoming subscriptions before converting this input to a timer')
            node = model['components'][name]
            previous = node['inputs'].get(port)
            if command.get('create') and previous is not None:
                raise ValueError('Port already exists')
            node['inputs'][port] = description
            component_inputs(node)
            if not model.get('subsystems'):
                activation_graph(model)
            validate(self, model)
            path = ['components', name, 'inputs', port]
            if previous is None:
                self.json_set(self.model, path, description)
            else:
                for field in previous.keys() - description.keys():
                    self.json_set(self.model, [*path, field], remove=True)
                for field, value in description.items():
                    if field not in previous or previous[field] != value:
                        self.json_set(self.model, [*path, field], value)
        elif action == 'add_component':
            model = loads(self.document(self.model).text)
            source = command.get('copy')
            if source:
                value = deepcopy(model['components'][source])
            else:
                value = {'inputs': {'clock': {'kind': 'timer', 'timer': {'mode': 'periodic', 'delay': .1}}}, 'outputs': {}}
            self._add_component(model, command['name'], value, source)
        elif action == 'remove_component':
            name = command['name']
            from .subsystems import require_private
            require_private(self, name)
            self.json_set(self.model, ['components', name], remove=True)
            model = loads(self.document(self.model).text)
            removed = []
            for index in range(len(model.get('subscriptions', [])) - 1, -1, -1):
                sub = model['subscriptions'][index]
                if sub.get('from', '').startswith(name + '.') or sub['to'].startswith(name + '.'):
                    removed.append(sub['id'])
                    self.json_set(self.model, ['subscriptions', str(index)], remove=True)
            for key in self.deployments:
                data = loads(self.document(key).text)
                if name in data.get('components', {}):
                    self.json_set(key, ['components', name], remove=True)
                for sub in removed:
                    if sub in data.get('subscriptions', {}):
                        self.json_set(key, ['subscriptions', sub], remove=True)
                if name in data.get('process_names', {}).get('components', {}):
                    self.json_set(key, ['process_names', 'components', name], remove=True)
        elif action == 'insert_component':
            model = self.application_model()
            subs = model['subscriptions']
            index = next((i for i, sub in enumerate(subs) if sub['id'] == command['subscription']), None)
            if index is None:
                raise ValueError('Choose an existing subscription')
            original = subs[index]
            source_field = 'from_topic' if 'from_topic' in original else 'from'
            component = command['component']
            create = command.get('create', False)
            if type(create) is not bool:
                raise ValueError('Create must be boolean')
            new_id = command['name']
            if not isinstance(new_id, str) or not new_id.strip() or any(sub['id'] == new_id for sub in subs):
                raise ValueError('Choose a nonempty, unique upstream subscription ID')
            connection_model = self.connection_model()
            if create:
                from .subsystems import name
                name(component)
                self._check_connection(original, require_contract=True)
                input_port, output_port = 'in', 'out'
                if source_field == 'from_topic':
                    description = connection_model['external_topics'][original[source_field]]
                else:
                    source, port = original[source_field].split('.')
                    description = connection_model['components'][source]['outputs'][port]
                contract = {'root': description['root']}
                if 'schema' in description:
                    schema = description['schema']
                    if source_field == 'from' and source in model.get('subsystems', {}):
                        schema_path = self.document(self.root_model).path.parent / schema
                        schema = os.path.relpath(schema_path, self.document(self.model).path.parent)
                    contract['schema'] = schema
                value = {'inputs': {input_port: {**contract, 'activates': {'message': [output_port]}}},
                         'outputs': {output_port: contract}}
                self._add_component(model, component, value)
            else:
                if component in (original.get('from', '').partition('.')[0], original['to'].partition('.')[0]):
                    raise ValueError('Choose an intermediate component distinct from both endpoints')
                input_port, output_port = command['input'], command['output']
                node = connection_model['components'].get(component, {})
                if input_port not in node.get('inputs', {}) or output_port not in node.get('outputs', {}):
                    raise ValueError('Choose an input and output on the intermediate component')
            upstream = {'id': new_id, source_field: original[source_field], 'to': component + '.' + input_port}
            self._inherit_reception(upstream, subs)
            path = ['subscriptions', str(index)]
            if source_field == 'from_topic':
                self.json_set(self.model, [*path, source_field], remove=True)
            publisher = component + '.' + output_port
            self.json_set(self.model, [*path, 'from'], publisher)
            self.json_set(self.model, ['subscriptions', '-'], upstream)
            # A new component receives and publishes with the original publisher's
            # schema. The original contract check covers the downstream leg.
            self._check_connection(upstream, require_contract=not create)
            self._check_connection({'from': publisher, 'to': original['to']}, require_contract=not create)
        elif action == 'duplicate_subscription':
            model = loads(self.document(self.model).text)
            subs = model.get('subscriptions', [])
            name = command['name']
            if not isinstance(name, str) or not name.strip():
                raise ValueError('Use a nonempty subscription ID')
            if any(sub['id'] == name for sub in subs):
                raise ValueError('Subscription ID already exists')
            source = next((sub for sub in subs if sub['id'] == command['copy']), None)
            if source is None:
                raise ValueError('Unknown subscription to duplicate')
            destination = command.get('to', '')
            if not isinstance(destination, str) or destination.count('.') != 1:
                raise ValueError('Use a destination input in component.port form')
            component, port = destination.split('.')
            if port not in self.connection_model().get('components', {}).get(component, {}).get('inputs', {}):
                raise ValueError('Unknown destination input')
            subscription = {**deepcopy(source), 'id': name, 'to': destination}
            self._inherit_reception(subscription, subs)
            self.json_set(self.model, ['subscriptions', '-'], subscription)
            for key in self.deployments:
                deployment = loads(self.document(key).text)
                if source['id'] in deployment.get('subscriptions', {}):
                    self.json_set(key, ['subscriptions', name], deepcopy(deployment['subscriptions'][source['id']]))
            self._check_connection(subscription)
        elif action == 'connect':
            model = loads(self.document(self.model).text)
            subs = model.get('subscriptions', [])
            source_key = 'from_topic' if command.get('external') else 'from'
            subscription = {'id': command['name'], source_key: command['from'], 'to': command['to']}
            if any(sub['id'] == subscription['id'] for sub in subs):
                raise ValueError('Subscription ID already exists')
            self._inherit_reception(subscription, subs)
            self.json_set(self.model, ['subscriptions', '-'], subscription)
            self._check_connection(subscription)
        elif action == 'move_subscription':
            from ose.delivery.policies import SubscriptionPolicy
            subscriptions = self.application_model()['subscriptions']
            index = next((i for i, sub in enumerate(subscriptions) if sub['id'] == command['subscription']), None)
            if index is None:
                raise ValueError('Choose an existing subscription')
            endpoints = {'from', 'from_topic', 'to'} & command.keys()
            if len(endpoints) != 1:
                raise ValueError('Move one subscription endpoint at a time')
            field, = endpoints
            endpoint = command[field]
            original = subscriptions[index]
            if not isinstance(endpoint, str) or not endpoint or original.get(field) == endpoint:
                raise ValueError('Choose a different endpoint')
            path = ['subscriptions', str(index)]
            subscription = {**original, field: endpoint}
            if field == 'to':
                self._inherit_reception(subscription, subscriptions)
                previous = SubscriptionPolicy.resolve(original.get('qos')).reception()
                if SubscriptionPolicy.resolve(subscription.get('qos')).reception() != previous:
                    self.json_set(self.model, [*path, 'qos'], subscription['qos'])
            else:
                if field == 'from_topic':
                    for key in self.deployments:
                        routes = loads(self.document(key).text).get('subscriptions', {})
                        if routes.get(original['id'], {}).get('routing', 'broker') != 'broker':
                            raise ValueError(f'External inputs require broker routing in {key}')
                other = 'from_topic' if field == 'from' else 'from'
                if other in subscription:
                    subscription.pop(other)
                    doc = self.document(self.model)
                    doc.text = doc.parsed().rename([*path, other], field)
            self.json_set(self.model, [*path, field], endpoint)
            self._check_connection(subscription, require_contract=True)
        elif action == 'set_reception':
            from ose.delivery.policies import SubscriptionPolicy
            model = loads(self.document(self.model).text)
            target = command['to']
            incoming = [(i, sub) for i, sub in enumerate(model.get('subscriptions', [])) if sub['to'] == target]
            if not incoming:
                raise ValueError('Connect an input before editing its reception policy')
            settings = command['reception']
            if not isinstance(settings, dict) or set(settings) - {'buffer', 'capacity', 'overflow', 'wait_timeout_ms'}:
                raise ValueError('Reception settings are buffer, capacity, overflow and wait_timeout_ms')
            reception = SubscriptionPolicy.resolve(settings).reception()
            for index, sub in incoming:
                self.json_set(self.model, ['subscriptions', str(index), 'qos'], {**sub.get('qos', {}), **reception})
            self._check_reception(target)
        elif action == 'workspace':
            for key in ('positions', 'groups', 'views', 'pinned'):
                if key in command:
                    self.workspace[key] = command[key]
        elif action == 'select_deployment':
            if command['file'] not in self.deployments:
                raise ValueError('Unknown deployment')
            self.selected_deployment = command['file']
            self.workspace['selected_deployment'] = command['file']
        elif action == 'deployment':
            path = self.resolve(self.document(self.model).path.parent / command['name'])
            if self.reserved(path):
                raise ValueError('Deployment path already exists')
            text = self.document(command['copy']).text if command.get('copy') else '{\n  "version": 1,\n  "components": {}\n}\n'
            key = self.load(path, 'deployment', create=True, text=text)
            self.deployments.append(key)
            self.workspace['deployments'] = self.deployments[:]
        elif action == 'create_document':
            path = self.resolve(command['name'])
            if self.reserved(path):
                raise ValueError('Source path already exists')
            self.load(path, 'schema', create=True, text=command.get('text', ''))
        elif action == 'export_schema':
            from .conversion import export_schema
            export_schema(self, command['file'], command['format'], command['name'])
        else:
            raise ValueError('Unknown command: ' + action)

    @staticmethod
    def _inherit_reception(subscription, subscriptions):
        from ose.delivery.policies import SubscriptionPolicy
        existing = next((sub for sub in subscriptions if sub['to'] == subscription['to']), None)
        if existing is not None:
            reception = SubscriptionPolicy.resolve(existing.get('qos')).reception()
            subscription['qos'] = {**subscription.get('qos', {}), **reception}

    def _check_reception(self, target):
        from ose.delivery.policies import SubscriptionPolicy, reception_policies
        model = loads(self.document(self.model).text)
        deployments = [loads(self.document(key).text) for key in self.deployments] or [{}]
        for deployment in deployments:
            if model.get('subsystems'):
                from .subsystems import flatten
                key = next(key for key in self.deployments if loads(self.document(key).text) == deployment)
                flat, actual, metadata, _ = flatten(self, deployment_key=key)
                component, port = target.split('.')
                endpoint = metadata['instances'][component]['interface']['inputs'][port] if component in model['subsystems'] else target
                resolved = []
                for sub in flat['subscriptions']:
                    if sub['to'] == endpoint:
                        transport = actual.get('subscriptions', {}).get(sub['id'], {}).get('transport', 'tcp')
                        resolved.append({'to': endpoint, 'policy': SubscriptionPolicy.resolve(sub.get('qos'), transport).to_dict()})
                reception_policies(resolved)
                continue
            resolved = []
            for sub in model.get('subscriptions', []):
                if sub['to'] != target:
                    continue
                transport = deployment.get('subscriptions', {}).get(sub['id'], {}).get('transport', 'tcp')
                policy = SubscriptionPolicy.resolve(sub.get('qos'), transport)
                resolved.append({'to': target, 'policy': policy.to_dict()})
            reception_policies(resolved)

    def _add_component(self, model, name, value, source=None):
        from .subsystems import set_member
        if not isinstance(name, str) or not name.strip() or '.' in name or name in model.get('components', {}) or name in model.get('subsystems', {}):
            raise ValueError('Use a unique component name without dots')
        self.json_set(self.model, ['components', name], value)
        for key in self.deployments:
            components = loads(self.document(key).text).get('components', {})
            execution = deepcopy(components[source]) if source and source in components else {
                'container': {'language': 'python', 'handler': f'components/{name}/handler.py'}}
            set_member(self, key, 'components', name, execution)

    def application_model(self):
        model = loads(self.document(self.model).text)
        if not isinstance(model, dict) or type(model.get('version')) is not int or model['version'] != 2:
            raise ValueError('Application model v2 is required; migrate v1 triggers and callbacks before using structured editing')
        return model

    def connection_model(self):
        from .subsystems import connection_model
        return connection_model(self)

    def _check_connection(self, subscription, *, require_contract=False):
        model = self.connection_model()
        from ose.modeling.activation import activation_graph
        from ose.modeling.validation import endpoint
        target, input_name = endpoint(subscription['to'], model['components'], 'inputs')
        consumer = model['components'][target]['inputs'][input_name]
        if consumer.get('kind') == 'timer':
            raise ValueError('Timer inputs cannot receive a subscription')
        # Match OSE's JSON number types; the editor's Decimal values are
        # retained for source edits, but timer validation expects int/float.
        activation_graph(model)
        if 'from' in subscription:
            source, output = subscription['from'].split('.')
            publisher = model['components'][source]['outputs'][output]
        else:
            publisher = model.get('external_topics', {}).get(subscription['from_topic'])
            if publisher is None:
                raise ValueError('Unknown external topic: ' + subscription['from_topic'])
        from ose_editor.component_commands import check_contract
        check_contract(self, model, publisher, consumer, required=require_contract)
        self._check_reception(subscription['to'])

    def rename(self, command):
        kind, old, new = command['kind'], command.get('old', ''), command['name']
        if not new or kind in ('component', 'port') and '.' in new:
            raise ValueError('Name must be nonempty and contain no dots for components/ports')
        model = loads(self.document(self.model).text)
        if kind in ('component', 'subsystem') and (new in model.get('components', {}) or new in model.get('subsystems', {})):
            raise ValueError('Component or subsystem name already exists')
        if kind == 'subsystem':
            from .subsystems import name
            name(new)
            self.document(self.model).text = JsonSource(self.document(self.model).text).rename(['subsystems', old], new)
            for index, sub in enumerate(model.get('subscriptions', [])):
                for field in ('from', 'to'):
                    if sub.get(field, '').startswith(old + '.'):
                        self.json_set(self.model, ['subscriptions', str(index), field], new + sub[field][len(old):])
            for key in self.deployments:
                if old in loads(self.document(key).text).get('subsystems', {}):
                    self.document(key).text = JsonSource(self.document(key).text).rename(['subsystems', old], new)
            self.rename_exposures(old, new)
            if 'subsystem:' + old in self.workspace['positions']:
                self.workspace['positions']['subsystem:' + new] = self.workspace['positions'].pop('subsystem:' + old)
        elif kind == 'component':
            self.document(self.model).text = JsonSource(self.document(self.model).text).rename(['components', old], new)
            for i, sub in enumerate(model.get('subscriptions', [])):
                for endpoint in ('from', 'to'):
                    if sub.get(endpoint, '').startswith(old + '.'):
                        self.json_set(self.model, ['subscriptions', str(i), endpoint], new + sub[endpoint][len(old):])
            for key in self.deployments:
                data = loads(self.document(key).text)
                for path in (['components', old], ['process_names', 'components', old]):
                    try:
                        self.document(key).text = JsonSource(self.document(key).text).rename(path, new)
                    except KeyError:
                        pass
            if old in self.workspace['positions']:
                self.workspace['positions'][new] = self.workspace['positions'].pop(old)
            for group in self.workspace['groups'].values():
                group['members'] = [new if item == old else item for item in group.get('members', [])]
            self.rename_exposures(old, new)
        elif kind == 'port':
            component, port = old.split('.')
            direction = command['direction']
            self.document(self.model).text = JsonSource(self.document(self.model).text).rename(['components', component, direction, port], new)
            if direction == 'outputs':
                for origin, desc in model['components'][component]['inputs'].items():
                    for event, outputs in desc.get('activates', {}).items():
                        if port in outputs:
                            self.json_set(self.model, ['components', component, 'inputs', origin, 'activates', event],
                                          [new if output == port else output for output in outputs])
            for i, sub in enumerate(model.get('subscriptions', [])):
                field = 'from' if direction == 'outputs' else 'to'
                if sub.get(field) == old:
                    self.json_set(self.model, ['subscriptions', str(i), field], component + '.' + new)
            self.rename_exposures(old, component + '.' + new, direction)
            from ose_editor.component_commands import validate
            validate(self)
        elif kind == 'subscription':
            for i, sub in enumerate(model.get('subscriptions', [])):
                if sub['id'] == new:
                    raise ValueError('Subscription ID already exists')
                if sub['id'] == old:
                    self.json_set(self.model, ['subscriptions', str(i), 'id'], new)
            for key in self.deployments:
                try:
                    self.document(key).text = JsonSource(self.document(key).text).rename(['subscriptions', old], new)
                except KeyError:
                    pass
        elif kind == 'parameter':
            self.document(self.model).text = JsonSource(self.document(self.model).text).rename(['shared_parameters', old], new)
            for name, component in model['components'].items():
                for alias, binding in component.get('parameter_bindings', {}).items():
                    if binding['path'] == old:
                        self.json_set(self.model, ['components', name, 'parameter_bindings', alias, 'path'], new)
            for instance, value in model.get('subsystems', {}).items():
                for alias, path in value.get('parameter_bindings', {}).items():
                    if path == old:
                        self.json_set(self.model, ['subsystems', instance, 'parameter_bindings', alias], new)
            for key in self.model_contexts.get(self.model, {}).get('definitions', []):
                for alias, binding in loads(self.document(key).text)['interface'].get('parameters', {}).items():
                    if binding['path'] == old:
                        self.json_set(key, ['interface', 'parameters', alias, 'path'], new)
            for key in self.deployments:
                data = loads(self.document(key).text)
                for identity, permissions in data.get('parameter_clients', {}).items():
                    for access in ('read', 'write'):
                        for index, path in enumerate(permissions.get(access, [])):
                            if path == old:
                                self.json_set(key, ['parameter_clients', identity, access, str(index)], new)
        else:
            self.rename_sdl(command)

    def rename_exposures(self, old, new, direction=None):
        for key in self.model_contexts.get(self.model, {}).get('definitions', []):
            interface = loads(self.document(key).text)['interface']
            for kind, field in (('inputs', 'to'), ('outputs', 'from')):
                if direction and direction != kind:
                    continue
                for alias, binding in interface.get(kind, {}).items():
                    value = binding[field]
                    if value == old or not direction and value.startswith(old + '.'):
                        self.json_set(key, ['interface', kind, alias, field], new + value[len(old):])

    def rename_sdl(self, command):
        key, path = command['file'], command['path']
        origin = SdlSource(self.document(key).text)
        node = origin.index[path]
        old, new = node['name'], command['name']
        if node['kind'] == 'package':
            if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*', new):
                raise ValueError('Use a valid qualified package name')
            affected = set().union(*(set(members) for members in self.schema_inputs.values() if key in members))
            for file in affected:
                doc = self.document(file)
                if doc.format != 'sdl':
                    raise ValueError('Package refactoring across descriptor formats is not yet available')
                parsed = SdlSource(doc.text)
                patches = []
                for other in parsed.index.values():
                    for prop_name, prop in other['properties'].items():
                        if other['kind'] == 'package' and prop_name == 'name' and prop['value'] == old:
                            patches.append((prop['start'], prop['end'], new))
                        elif prop_name in ('type', 'target', 'expression', 'dimensions'):
                            for match in re.finditer(r'(?<![\w.])' + re.escape(old) + r'(?=\.)', prop['value']):
                                patches.append((prop['start'] + match.start(), prop['start'] + match.end(), new))
                doc.text = parsed.patches(patches)
            self.rename_model_roots(affected, lambda root: new + root[len(old):] if root.startswith(old + '.') else None)
            return
        if not re.fullmatch(r'[^\W\d]\w*', new):
            raise ValueError('Use a valid SDL declaration name')
        full_old = '.'.join(filter(None, (origin.package, old)))
        full_new = '.'.join(filter(None, (origin.package, new)))
        scopes = [set(members) for members in self.schema_inputs.values() if key in members]
        affected = set().union(*scopes) if scopes else {key}
        for file in affected:
            doc = self.document(file)
            if doc.format != 'sdl':
                raise ValueError('Cross-format renames require editing the descriptor references in the preview first')
            parsed = SdlSource(doc.text)
            patches = []
            for other in parsed.index.values():
                if file == key and other['path'] == path:
                    prop = other['properties']['name']
                    patches.append((prop['start'], prop['end'], new))
                for prop_name in ('type', 'target', 'expression', 'dimensions'):
                    if prop_name not in other['properties']:
                        continue
                    prop = other['properties'][prop_name]
                    pattern = r'(?<![\w.])(?:\.?\w+\.)*\w+(?![\w.])'
                    for match in re.finditer(pattern, prop['value']):
                        ref = match[0]
                        resolved = ref[1:] if ref.startswith('.') else ref if '.' in ref else '.'.join(filter(None, (parsed.package, ref)))
                        if resolved == full_old:
                            replacement = new if '.' not in ref else ('.' + new if ref.startswith('.') and not origin.package else full_new)
                            patches.append((prop['start'] + match.start(), prop['start'] + match.end(), replacement))
            doc.text = parsed.patches(patches)
        self.rename_model_roots({key}, lambda root: full_new if root == full_old else None)

    def rename_model_roots(self, affected, replacement):
        for key in self.model_contexts:
            model = loads(self.document(key).text)
            descriptions = []
            for name, component in model.get('components', {}).items():
                for direction in ('inputs', 'outputs', 'recording_types'):
                    descriptions.extend((['components', name, direction, port], desc)
                                        for port, desc in component.get(direction, {}).items())
            for kind in ('external_topics', 'shared_parameters'):
                descriptions.extend(([kind, name], desc) for name, desc in model.get(kind, {}).items())
            for path, desc in descriptions:
                root = desc.get('root')
                if not isinstance(root, str):
                    continue
                schema = desc.get('schema', model.get('schemas'))
                schema = self.schema_contexts.get(key, {}).get(schema, schema)
                changed = replacement(root)
                if changed is not None and affected.intersection(self.schema_inputs.get(schema, [])):
                    self.json_set(key, [*path, 'root'], changed)

    @staticmethod
    def identity_changes(key, old, new):
        if not key.endswith('.sdl'):
            return []
        try:
            a, b = SdlSource(old), SdlSource(new)
            def identities(source):
                result = {}
                for root in source.nodes:
                    if root['kind'] != 'message':
                        continue
                    ordinal = 0
                    def fields(nodes, chain):
                        nonlocal ordinal
                        for node in nodes:
                            name = '.'.join([*chain, node['name']])
                            result[(name, 'field ID')] = node['effective_id']
                            if node.get('anonymous'):
                                ordinal += 1
                                result[(name, 'anonymous type')] = root['name'] + '$' + str(ordinal)
                            fields(node['children'], [*chain, node['name']])
                    fields(root['children'], [root['name']])
                return result
            previous, current = identities(a), identities(b)
            return [{'field': field, 'kind': kind, 'before': previous[(field, kind)], 'after': value}
                    for (field, kind), value in current.items() if (field, kind) in previous and previous[(field, kind)] != value]
        except ValueError:
            return []

    def handlers(self):
        result = set()
        for key, document in self.documents.items():
            if not document.active or document.role != 'deployment':
                continue
            try:
                for component in loads(self.document(key).text).get('components', {}).values():
                    handler = component.get('container', {}).get('handler')
                    if handler:
                        result.add(handler)
            except (ValueError, AttributeError):
                continue
        return sorted(result)

    def projection(self):
        from .starter import commands, LANGUAGES
        from .subsystems import port_projection
        ports, composition_errors = port_projection(self)
        result, diagnostics = {}, [*self.discovery_errors, *composition_errors]
        if self.recovery_warning:
            diagnostics.append({'severity': 'warning', 'origin': 'recovery', 'message': self.recovery_warning})
        for key, doc in self.documents.items():
            if not doc.active:
                continue
            item = {'id': key, 'role': doc.role, 'format': doc.format, 'dirty': doc.dirty, 'writable': os.access(doc.path if doc.path.exists() else doc.path.parent if doc.path.parent.exists() else self.root, os.W_OK), 'stale': False}
            try:
                parsed = doc.parsed()
                if isinstance(parsed, SdlSource):
                    item.update(nodes=parsed.nodes, package=parsed.package, comments=parsed.comments())
                elif parsed is not None:
                    item.update(value=web(parsed.root.value), tree=parsed.tree())
                self.last_valid[key] = deepcopy(item)
            except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
                item.update(deepcopy(self.last_valid.get(key, {})))
                item.update(stale=True, dirty=doc.dirty, error=str(error))
                diagnostics.append(source_diagnostic(error, key, doc.text, revision=self.revision))
            result[key] = item
        validation = self.last_validation if self.last_validation and self.last_validation.get('revision') == self.revision else None
        if not result.get(self.model, {}).get('stale'):
            try:
                self.application_model()
            except ValueError as error:
                diagnostics.append({'severity': 'error', 'origin': 'OSE', 'file': self.model, 'message': str(error)})
        return {'name': self.root.name, 'revision': self.revision, 'model': self.model, 'deployments': self.deployments,
                'selected_deployment': self.selected_deployment, 'documents': result, 'schema_inputs': self.schema_inputs,
                'workspace': deepcopy(self.workspace), 'diagnostics': diagnostics, 'validation': validation,
                'subsystems': ports, 'model_contexts': deepcopy(self.model_contexts),
                'definitions': deepcopy(self.subsystem_definitions), 'schema_contexts': deepcopy(self.schema_contexts),
                'starter_languages': LANGUAGES if self.can_initialize() else {},
                'starter_commands': commands(self),
                'saved_revision': self.saved_revision, 'sources_dirty': self.sources_dirty,
                'dirty': self.sources_dirty or self.workspace != self.workspace_baseline,
                'can_undo': bool(self.history), 'can_redo': bool(self.redo_history), 'recovery': bool(self.recovery), 'draft_recovery': bool(self.draft_recovery)}

    def differences(self):
        return [{'file': key, 'diff': ''.join(difflib.unified_diff((doc.baseline or b'').decode().splitlines(True), ([] if doc.deleted else doc.text.splitlines(True)), fromfile=key, tofile=key))}
                for key, doc in self.documents.items() if doc.active and doc.dirty or doc.deleted]

    @property
    def sources_dirty(self):
        return any(doc.deleted or (doc.active and doc.dirty) for doc in self.documents.values())

    def save(self, revision, allow_invalid=False, replace=atomic_write):
        with self.mutex:
            self.check_revision(revision)
            projection = self.projection()
            failed_validation = self.last_validation and self.last_validation.get('revision') == self.revision and self.last_validation.get('status') == 'failed'
            if (any(item['severity'] == 'error' for item in projection['diagnostics']) or failed_validation) and not allow_invalid:
                raise ValueError('Draft has errors; explicitly choose Save draft')
            conflicts = []
            for key, doc in self.documents.items():
                if not doc.active and not doc.deleted:
                    continue
                self.resolve(doc.path)
                if (doc.dirty or doc.deleted) and doc.path.exists() and not os.access(doc.path, os.W_OK):
                    raise ValueError('Source is read-only: ' + key)
                current = doc.path.read_bytes() if doc.path.exists() else None
                if current != doc.baseline:
                    conflicts.append({'file': key, 'baseline': (doc.baseline or b'').decode(), 'draft': doc.text, 'disk': (current or b'').decode()})
            if conflicts:
                error = Conflict('Files changed outside the editor')
                error.conflicts = conflicts
                raise error
            entries = []
            for key, doc in self.documents.items():
                if doc.active and doc.dirty or doc.deleted:
                    entries.append({'path': str(doc.path), 'old': base64.b64encode(doc.baseline).decode() if doc.baseline is not None else None,
                                    'new': None if doc.deleted else base64.b64encode(doc.text.encode()).decode(), 'mode': stat.S_IMODE(doc.path.stat().st_mode) if doc.path.exists() else 0o600})
            if entries:
                journal = {'version': 1, 'entries': entries}
                atomic_write(self.state / 'save-journal.json', json.dumps(journal).encode())
                try:
                    for entry in entries:
                        if entry['new'] is None:
                            Path(entry['path']).unlink()
                        else:
                            replace(Path(entry['path']), base64.b64decode(entry['new']), entry['mode'])
                except BaseException:
                    self.recovery = journal
                    raise
                (self.state / 'save-journal.json').unlink()
                for doc in self.documents.values():
                    if doc.active:
                        doc.baseline = doc.text.encode()
                    elif doc.deleted:
                        doc.baseline = None
                        doc.deleted = False
            atomic_write(self.state / 'workspace.json', json.dumps(self.workspace, indent=2).encode())
            self.workspace_baseline = deepcopy(self.workspace)
            (self.state / 'draft.json').unlink(missing_ok=True)
            self.change()
            self.saved_revision = self.revision
            return self.projection()

    def persist_draft(self):
        data = {'version': 1, 'files': {key: {'path': str(doc.path), 'text': doc.text, 'role': doc.role,
            'baseline': base64.b64encode(doc.baseline).decode() if doc.baseline is not None else None,
            'created': doc.created, 'active': doc.active, 'deleted': doc.deleted} for key, doc in self.documents.items() if doc.active or doc.deleted},
            'workspace': self.workspace, 'deployments': self.deployments, 'selected': self.selected_deployment}
        encoded = json.dumps(data).encode()
        try:
            if len(encoded) <= 64 * 1024 * 1024:
                atomic_write(self.state / 'draft.json', encoded)
                self.recovery_warning = None
            else:
                (self.state / 'draft.json').unlink(missing_ok=True)
                self.recovery_warning = 'Unsaved draft exceeds the 64 MiB recovery limit; save sources to retain it.'
        except OSError:
            self.recovery_warning = 'Unsaved draft recovery could not be written; save sources to retain this revision.'

    def _read_draft(self):
        path = self.state / 'draft.json'
        if not path.is_file():
            return None
        if path.stat().st_size > 64 * 1024 * 1024:
            raise ValueError('Draft recovery exceeds the 64 MiB limit')
        data = json.loads(path.read_text())
        if data.get('version') != 1:
            raise ValueError('Unsupported draft recovery version')
        for item in data['files'].values():
            self.resolve(item['path'])
        return data

    def recover_draft(self, revision, restore):
        with self.mutex:
            if revision != self.revision or self.recovery:
                raise Conflict('Reload the project and resolve any interrupted save first')
            data = self.draft_recovery
            if not data:
                raise ValueError('No recovered draft is available')
            if restore:
                for key, item in data['files'].items():
                    path = self.resolve(item['path'])
                    current = path.read_bytes() if path.exists() else None
                    baseline = base64.b64decode(item['baseline']) if item['baseline'] is not None else None
                    if current != baseline:
                        raise Conflict('Recovered draft baseline changed on disk: ' + key)
                before = self.snapshot()
                for key, item in data['files'].items():
                    path = self.resolve(item['path'])
                    registered = self.load(path, item['role'], create=True, text=item['text'])
                    if registered != key:
                        raise ValueError('Recovered source roots no longer match this project')
                    doc = self.documents[key]
                    doc.text, doc.active, doc.created, doc.deleted = item['text'], item['active'], item['created'], item['deleted']
                self.workspace = deepcopy(data['workspace'])
                self.deployments = data['deployments']
                self.selected_deployment = data['selected']
                self.history.append((before, self.snapshot()))
            self.draft_recovery = None
            (self.state / 'draft.json').unlink(missing_ok=True)
            self.change()
            if restore:
                self.persist_draft()
            return self.projection()

    def _read_recovery(self):
        path = self.state / 'save-journal.json'
        if not path.exists():
            return None
        data = json.loads(path.read_text())
        if data.get('version') != 1:
            raise ValueError('Unsupported save recovery version')
        for entry in data['entries']:
            self.resolve(entry['path'])
        return data

    def recover(self, choice):
        with self.mutex:
            if choice not in ('restore', 'complete') or not self.recovery:
                raise ValueError('Choose restore or complete for an interrupted save')
            for entry in self.recovery['entries']:
                path = self.resolve(entry['path'])
                current = path.read_bytes() if path.exists() else None
                old = base64.b64decode(entry['old']) if entry['old'] is not None else None
                new = base64.b64decode(entry['new']) if entry['new'] is not None else None
                if current not in (old, new):
                    raise Conflict('Recovery file changed externally: ' + str(path))
            for entry in self.recovery['entries']:
                path = self.resolve(entry['path'])
                value = entry['new'] if choice == 'complete' else entry['old']
                if value is None:
                    if path.exists():
                        path.unlink()
                else:
                    atomic_write(path, base64.b64decode(value), entry['mode'])
            (self.state / 'save-journal.json').unlink()
            self.recovery = None
            if choice == 'complete':
                self.draft_recovery = None
                (self.state / 'draft.json').unlink(missing_ok=True)
            for doc in self.documents.values():
                if doc.path.exists():
                    doc.baseline = doc.path.read_bytes()
                    doc.text = doc.baseline.decode()
            self.change()
            self.saved_revision = self.revision
            return self.projection()
