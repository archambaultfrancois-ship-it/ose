"""Editable application starters created through the normal draft transaction."""
import json
import os
from pathlib import Path
import shlex

from .json_source import loads


LANGUAGES = {'python': 'Python', 'c': 'C', 'rust': 'Rust', 'java': 'Java', 'ada': 'Ada'}
TEMPLATES = Path(__file__).with_name('starter_sources')


def handler_files(language, component):
    if language == 'java':
        return (component.title() + '.java',)
    if language == 'ada':
        return (component + '_handler.adb', component + '_handler.ads')
    return ('handler.' + {'python': 'py', 'c': 'c', 'rust': 'rs'}[language],)


def initialize(project, command):
    if not project.can_initialize():
        raise ValueError('The starter requires a new model and deployment')
    preset = command.get('preset')
    if preset not in ('blank', 'example'):
        raise ValueError('Choose a blank project or a runnable example')
    model_doc = project.document(project.model)
    model = loads(model_doc.text)
    schema = project.resolve(project.root / 'schemas/tick.sdl')
    model['schemas'] = os.path.relpath(schema, model_doc.path.parent)
    sources = {}
    if preset == 'example':
        for component in ('producer', 'receiver'):
            language = command.get(component)
            if not isinstance(language, str) or language not in LANGUAGES:
                raise ValueError(f'Choose a supported language for the {component}')
            files = [project.resolve(project.root / 'components' / component / name)
                     for name in handler_files(language, component)]
            sources[component] = (language, files)
        model['components'] = {
            'producer': {'inputs': {'clock': {'kind': 'timer', 'timer': {'mode': 'periodic', 'delay': 0.5},
                                              'activates': {'timeout': ['out']}}},
                         'outputs': {'out': {'root': 'Tick'}}},
            'receiver': {'inputs': {'input': {'root': 'Tick'}}, 'outputs': {}},
        }
        model['subscriptions'] = [{'id': 'ticks', 'from': 'producer.out', 'to': 'receiver.input'}]
    paths = [schema, *(file for _, files in sources.values() for file in files)]
    for path in paths:
        if not path.is_relative_to(project.root):
            raise ValueError('Starter files must stay inside the project directory')
        if project.reserved(path):
            raise ValueError('Starter file already exists: ' + project.key(path))
    project.load(schema, 'schema', create=True, text='message Tick {\n    1: required uint32 count;\n}\n')
    model_doc.text = json.dumps(model, indent=2) + '\n'
    for key in project.deployments:
        deployment = project.document(key)
        components = {}
        for component, (language, files) in sources.items():
            container = {'language': language, 'handler': os.path.relpath(files[0], deployment.path.parent)}
            if language == 'java':
                container['class'] = files[0].stem
            elif language == 'ada':
                container['unit'] = files[0].stem
            components[component] = {'container': container}
        deployment.text = json.dumps({'version': 1, 'execution': 'local', 'components': components}, indent=2) + '\n'
    if sources:
        project.workspace['starter_sources'] = [
            project.load(path, 'handler', create=True, text=(TEMPLATES / language / component / path.name).read_text())
            for component, (language, files) in sources.items() for path in files]


def commands(project):
    if not project.workspace.get('starter_sources') or project.model != project.root_model or not project.selected_deployment:
        return None
    arguments = ['ose', 'build']
    for flag, key, default in (('--model', project.model, 'model.json'),
                               ('--deployment', project.selected_deployment, 'deployment.json')):
        relative = os.path.relpath(project.document(key).path, project.root)
        if relative != default:
            arguments += [flag, relative]
    return [shlex.join(arguments), 'ose run --mode simulated --duration 3']
