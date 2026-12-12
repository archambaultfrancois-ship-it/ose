"""HTTP access boundaries and public OSE/SDL validation integration."""
from contextlib import ExitStack
from pathlib import Path
import shutil
import tempfile
import time
import unittest

from fastapi.testclient import TestClient

from ose_editor.api import create_app
from ose_editor.project import Project
from deployment_fixture import split_deployments


ROOT = Path(__file__).resolve().parents[2]


class ApiTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ose-editor-api-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'app'
        shutil.copytree(ROOT / 'vibration-watch', self.root, ignore=shutil.ignore_patterns('build', '__pycache__', '.ose-ws', '.ose-editor'))
        split_deployments(self.root)
        self.project = Project(self.root)
        self.app = create_app(self.project, ROOT / 'sdl', token='test-editor-token-that-is-never-a-project-secret')
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        self.client = contexts.enter_context(TestClient(self.app))
        self.headers = {'Authorization': 'Bearer test-editor-token-that-is-never-a-project-secret'}

    def get(self, path):
        return self.client.get('/api/v1/' + path, headers=self.headers)

    def post(self, path, data):
        return self.client.post('/api/v1/' + path, json=data, headers=self.headers)

    def command(self, command):
        revision = self.get('project').json()['revision']
        preview = self.post('commands/prepare', {'revision': revision, 'command': command})
        self.assertEqual(preview.status_code, 200, preview.text)
        result = self.post('commands/apply', {'revision': revision, 'id': preview.json()['id']})
        self.assertEqual(result.status_code, 200, result.text)
        return result.json()

    def wait(self, job):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            result = self.get('validation/' + job['id']).json()
            if result['status'] not in ('queued', 'running'):
                return result
            time.sleep(.05)
        self.fail('Validation job timed out')

    def test_access_token_and_origin_checks(self):
        self.assertEqual(self.client.get('/api/v1/project').status_code, 401)
        response = self.client.get('/api/v1/project', headers={**self.headers, 'Origin': 'https://untrusted.example'})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.get('project').status_code, 200)
        self.assertTrue(self.client.get('/api/v1/auth').json()['auth_required'])

    def test_direct_local_access_without_a_token_keeps_host_and_origin_checks(self):
        app = create_app(self.project, ROOT / 'sdl')
        client = TestClient(app, base_url='http://127.0.0.1:8082')
        self.addCleanup(client.close)
        self.assertFalse(client.get('/api/v1/auth').json()['auth_required'])
        project = client.get('/api/v1/project')
        self.assertEqual(project.status_code, 200)
        response = client.post('/api/v1/commands/prepare', json={
            'revision': project.json()['revision'],
            'command': {'action': 'set', 'file': 'model.json', 'path': ['name'], 'literal': '"Local edit"'}})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(client.get('/api/v1/project', headers={'Origin': 'https://untrusted.example'}).status_code, 403)
        self.assertEqual(client.get('/api/v1/project', headers={'Host': 'untrusted.example'}).status_code, 403)

    def test_frontend_is_local_and_capabilities_are_explicit(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('<html lang="en">', response.text)
        self.assertNotIn('https://', response.text)
        capabilities = self.get('capabilities').json()
        self.assertEqual(capabilities['model_version'], 2)
        self.assertEqual(capabilities['model_versions'], [2])
        self.assertTrue(capabilities['business_code_execution'])
        self.assertIn('sdl', capabilities['formats'])

    def test_validation_rejects_legacy_application_versions(self):
        state = self.command({'action': 'set', 'file': 'model.json', 'path': ['version'], 'literal': '1'})
        job = self.post('validation', {'revision': state['revision']}).json()
        result = self.wait(job)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('Application model v2 is required', result['diagnostics'][0]['message'])

    def test_full_authoring_journey_validates_unsaved_then_saved_sources(self):
        state = self.command({'action': 'rename', 'kind': 'component', 'old': 'sensor_1', 'name': 'new_sensor'})
        self.assertIn('"sensor_1"', (self.root / 'model.json').read_text())
        job = self.post('validation', {'revision': state['revision'], 'deployment': 'deployment.local.json'}).json()
        result = self.wait(job)
        self.assertEqual(result['status'], 'passed', result)
        saved = self.post('save', {'revision': state['revision']})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertIn('"new_sensor"', (self.root / 'model.json').read_text())
        self.assertFalse((self.root / 'build').exists(), 'Validation must not generate application build outputs')

    def test_authoritative_validation_reports_invalid_qos(self):
        state = self.command({'action': 'set', 'file': 'model.json', 'path': ['subscriptions', '0', 'qos', 'buffer'], 'literal': '"latest"'})
        job = self.post('validation', {'revision': state['revision']}).json()
        result = self.wait(job)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('latest', result['diagnostics'][0]['message'])

    def test_handler_source_warnings_cover_callbacks_and_timers_in_selected_deployment(self):
        deployment = 'deployment.local.json'
        self.command(dict(action='set', file=deployment, path=['components', 'observer'],
                          literal='{"command":["observer"]}'))
        self.command(dict(action='set', file=deployment, path=['components', 'sensor_1', 'container', 'handler'],
                          literal='"components/missing.c"'))
        self.command(dict(action='set', file=deployment, path=['components', 'analyzer_2'],
                          literal='{"command":["analyzer"]}'))
        state = self.command(dict(action='configure_input', component='analyzer_2', port='input',
                                 description={'root': 'SignalBlock', 'mode': 'pull'}))
        result = self.wait(self.post('validation', {'revision': state['revision'], 'deployment': deployment}).json())
        self.assertEqual(result['status'], 'passed', result)
        warnings = result['diagnostics']
        self.assertEqual({(item['severity'], item['file'], tuple(item['path'])) for item in warnings},
                         {('warning', deployment, ('components', 'observer')),
                          ('warning', deployment, ('components', 'sensor_1', 'container', 'handler'))})
        self.assertTrue(any('input (callback)' in item['message'] for item in warnings))
        self.assertTrue(any('clock (timer)' in item['message'] for item in warnings))
        result = self.wait(self.post('validation', {'revision': state['revision'],
                                                   'deployment': 'deployment.cluster.json'}).json())
        self.assertEqual(result['status'], 'passed', result)
        self.assertEqual(result['diagnostics'], [])

    def test_handler_warning_offers_an_undoable_stub_for_the_missing_timer_method(self):
        state = self.command(dict(action='configure_input', component='observer', port='yo',
            description={'kind': 'timer', 'timer': {'mode': 'periodic', 'delay': .1}}))
        deployment = 'deployment.local.json'
        handler = 'components/observer/handler.py'
        result = self.wait(self.post('validation', {'revision': state['revision'], 'deployment': deployment}).json())
        self.assertEqual(result['status'], 'passed', result)
        warning, = result['diagnostics']
        self.assertEqual(warning['severity'], 'warning')
        self.assertEqual(warning['file'], handler)
        self.assertIn('observer: Could not find on_yo (timer)', warning['message'])
        original = (self.root / handler).read_text()
        command = dict(action='stub_callbacks', file=handler, **warning['callback_stub'])
        preview = self.post('commands/prepare', {'revision': state['revision'], 'command': command})
        self.assertEqual(preview.status_code, 200, preview.text)
        change, = preview.json()['changes']
        self.assertEqual(change['file'], handler)
        stub = 'def on_yo(ctx, input):\n    ctx.log("WARNING", "on_yo is not implemented", logger="ose.callbacks")\n'
        self.assertIn('+    ctx.log("WARNING", "on_yo is not implemented"', change['diff'])
        self.assertEqual(self.project.document(handler).text, original)
        state = self.post('commands/apply', {'revision': state['revision'], 'id': preview.json()['id']}).json()
        self.assertEqual(self.project.document(handler).text, original + '\n\n' + stub)
        self.assertEqual((self.root / handler).read_text(), original)
        duplicate = self.post('commands/prepare', {'revision': state['revision'], 'command': command})
        self.assertEqual(duplicate.status_code, 422, duplicate.text)
        result = self.wait(self.post('validation', {'revision': state['revision'], 'deployment': deployment}).json())
        self.assertEqual(result['status'], 'passed', result)
        self.assertEqual(result['diagnostics'], [])
        self.assertEqual(self.post('undo', {'revision': state['revision']}).status_code, 200)
        self.assertEqual(self.project.document(handler).text, original)

    def test_missing_python_handler_can_be_created_with_all_activating_callbacks(self):
        deployment = 'deployment.local.json'
        handler = 'components/missing/handler.py'
        for port, description in {
            'sample': {'kind': 'timer', 'timer': {'mode': 'periodic', 'delay': .1}},
            'cached': {'root': 'Alarm', 'schema': 'components/observer/observer_alarm.sdl', 'mode': 'pull'},
        }.items():
            self.command(dict(action='configure_input', component='observer', port=port, description=description))
        state = self.command(dict(action='set', file=deployment, path=['components', 'observer', 'container', 'handler'],
                                  literal=f'"{handler}"'))
        result = self.wait(self.post('validation', {'revision': state['revision'], 'deployment': deployment}).json())
        self.assertEqual(result['status'], 'passed', result)
        warning, = result['diagnostics']
        command = dict(action='create_python_handler', **warning['handler_creation'])
        preview = self.post('commands/prepare', {'revision': state['revision'], 'command': command})
        self.assertEqual(preview.status_code, 200, preview.text)
        change, = preview.json()['changes']
        self.assertEqual(change['file'], handler)
        self.assertIn('+def on_input(ctx, input):', change['diff'])
        self.assertIn('+def on_sample(ctx, input):', change['diff'])
        self.assertIn('ctx.log("WARNING"', change['diff'])
        self.assertNotIn('on_cached', change['diff'])
        self.assertFalse((self.root / handler).exists())
        applied = self.post('commands/apply', {'revision': state['revision'], 'id': preview.json()['id']}).json()
        self.assertIn(handler, applied['documents'])
        self.assertFalse((self.root / handler).exists())
        undone = self.post('undo', {'revision': applied['revision']}).json()
        self.assertNotIn(handler, undone['documents'])
        redone = self.post('redo', {'revision': undone['revision']}).json()
        result = self.wait(self.post('validation', {'revision': redone['revision'], 'deployment': deployment}).json())
        self.assertEqual(result['diagnostics'], [])
        self.assertEqual(self.post('save', {'revision': redone['revision']}).status_code, 200)
        self.assertIn('def on_sample(ctx, input):', (self.root / handler).read_text())

    def test_deleted_python_handler_can_be_recreated_in_the_open_project(self):
        deployment = 'deployment.local.json'
        handler = 'components/observer/handler.py'
        path = self.root / handler
        original = path.read_bytes()
        path.unlink()
        revision = self.project.revision
        result = self.wait(self.post('validation', {'revision': revision, 'deployment': deployment}).json())
        warning, = result['diagnostics']
        command = dict(action='create_python_handler', **warning['handler_creation'])
        preview = self.post('commands/prepare', {'revision': revision, 'command': command})
        self.assertEqual(preview.status_code, 200, preview.text)
        change, = preview.json()['changes']
        self.assertIn('@@ -0,0', change['diff'])
        self.assertEqual(self.project.document(handler).baseline, original)
        path.write_bytes(original)
        payload = {'revision': revision, 'id': preview.json()['id']}
        self.assertEqual(self.post('commands/apply', payload).status_code, 409)
        self.assertEqual(path.read_bytes(), original)
        path.unlink()
        applied = self.post('commands/apply', payload).json()
        saved = self.post('save', {'revision': applied['revision']})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertIn('ctx.log("WARNING", "on_input is not implemented"', path.read_text())

    def test_input_execution_preview_validates_unsaved_model_and_preserves_disk(self):
        disk = (self.root / 'model.json').read_bytes()
        state = self.command({'action': 'configure_input', 'component': 'sensor_1', 'port': 'clock',
                              'description': {'kind': 'timer', 'timer': {'mode': 'one_shot', 'delay': .25, 'start': 'manual'},
                                              'activates': {'timeout': ['signal']}}})
        self.assertEqual((self.root / 'model.json').read_bytes(), disk)
        result = self.wait(self.post('validation', {'revision': state['revision'], 'deployment': 'deployment.local.json'}).json())
        self.assertEqual(result['status'], 'passed', result)
        before = self.project.snapshot()
        response = self.post('commands/prepare', {'revision': state['revision'], 'command': {
            'action': 'configure_input', 'component': 'analyzer_1', 'port': 'input',
            'description': {'kind': 'timer', 'timer': {'mode': 'periodic', 'delay': .1}}}})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertIn('Disconnect', response.json()['message'])
        self.assertEqual(self.project.snapshot(), before)

    def test_connection_guidance_checks_unconnected_scoped_contracts(self):
        self.command({'action': 'create_document', 'name': 'overrides/strict.sdl',
                      'text': 'message Alarm { 9: uint32 required_extra; }\n'})
        self.command({'action': 'set', 'file': 'model.json',
                      'path': ['components', 'observer', 'inputs', 'strict'],
                      'literal': '{"root":"Alarm","schema":"overrides/strict.sdl","mode":"pull"}'})
        # A command-based component may use distinct versions of one root;
        # generated wrappers additionally constrain their combined type set.
        self.command({'action': 'set', 'file': 'deployment.local.json', 'path': ['components', 'observer'],
                      'literal': '{"command":["unused-handler"]}'})
        state = self.command({'action': 'set', 'file': 'model.json', 'path': ['external_topics'],
                              'literal': '{"ambient.topic":{"root":"Alarm"}}'})
        result = self.wait(self.post('validation', {'revision': state['revision'], 'deployment': 'deployment.local.json'}).json())
        self.assertEqual(result['status'], 'passed', result)
        reports = {(item['publisher_schema'], item['consumer_schema'], item['root']): item
                   for item in result['connection_contracts']}
        self.assertTrue(reports['schemas', 'components/observer/observer_alarm.sdl', 'Alarm']['compatible'])
        self.assertFalse(reports['schemas', 'overrides/strict.sdl', 'Alarm']['compatible'])
        before = self.project.snapshot()
        rejected = self.post('commands/prepare', {'revision': state['revision'], 'command': {
            'action': 'connect', 'name': 'outside', 'from': 'ambient.topic', 'to': 'observer.strict', 'external': True}})
        self.assertEqual(rejected.status_code, 422, rejected.text)
        self.assertIn('Incompatible SDL contract', rejected.json()['message'])
        self.assertEqual(self.project.snapshot(), before)
        # A later revision must not reuse an old compatibility verdict.
        state = self.command({'action': 'source', 'file': 'overrides/strict.sdl', 'text': 'message Alarm {}\n'})
        self.assertIsNone(state['validation'])
        accepted = self.post('commands/prepare', {'revision': state['revision'], 'command': {
            'action': 'connect', 'name': 'outside', 'from': 'ambient.topic', 'to': 'observer.strict', 'external': True}})
        self.assertEqual(accepted.status_code, 200, accepted.text)

    def test_syntax_and_revision_errors_have_actionable_status_codes(self):
        response = self.post('commands/prepare', {'revision': 'stale', 'command': {'action': 'workspace'}})
        self.assertEqual(response.status_code, 409)
        self.command({'action': 'source', 'file': 'schemas/analysis.sdl', 'text': 'message Broken {'})
        state = self.get('project').json()
        self.assertTrue(state['documents']['schemas/analysis.sdl']['stale'])
        response = self.post('save', {'revision': state['revision']})
        self.assertEqual(response.status_code, 422)

    def test_unknown_and_outside_documents_are_not_readable(self):
        for name in ('../private.json', '/etc/passwd', '.ose-editor/access.token'):
            self.assertEqual(self.get('document?file=' + name).status_code, 422)

    def test_validation_of_changed_schema_uses_the_draft(self):
        state = self.command({'action': 'sdl_edit', 'file': 'schemas/analysis.sdl', 'path': '/0/0', 'property': 'type', 'value': 'UnknownType'})
        result = self.wait(self.post('validation', {'revision': state['revision'], 'schema': 'schemas'}).json())
        self.assertEqual(result['status'], 'failed')
        self.assertIn('UnknownType', result['diagnostics'][0]['message'])

    def test_validation_does_not_execute_build_commands_or_handlers(self):
        marker = self.root / 'must-not-exist'
        command = '["' + str(Path(__import__('sys').executable)) + '", "-c", "open(\'' + str(marker) + '\',\'w\').write(\'executed\')"]'
        state = self.command({'action': 'set', 'file': 'deployment.local.json', 'path': ['components', 'sensor_1', 'build'], 'literal': '[' + command + ']'})
        result = self.wait(self.post('validation', {'revision': state['revision'], 'deployment': 'deployment.local.json'}).json())
        self.assertEqual(result['status'], 'passed', result)
        self.assertFalse(marker.exists())

    def test_export_is_previewed_outside_inputs_and_keeps_the_original(self):
        original = (self.root / 'schemas/analysis.sdl').read_bytes()
        self.command({'action': 'export_schema', 'file': 'schemas/analysis.sdl', 'format': 'json', 'name': 'exports/analysis.sdl.json'})
        document = self.get('document?file=exports/analysis.sdl.json').json()
        self.assertIn('"Analysis"', document['text'])
        self.assertNotIn('generated_by', document['text'])
        self.assertEqual((self.root / 'schemas/analysis.sdl').read_bytes(), original)
        self.assertFalse((self.root / 'exports/analysis.sdl.json').exists())
        response = self.post('commands/prepare', {'revision': self.project.revision, 'command': {
            'action': 'export_schema', 'file': 'schemas/analysis.sdl', 'format': 'json', 'name': 'schemas/analysis.sdl.json'}})
        self.assertEqual(response.status_code, 422)

    def test_job_responses_are_detached_from_worker_owned_state(self):
        state = self.get('project').json()
        job = self.post('validation', {'revision': state['revision']}).json()
        snapshot = self.app.state.validator.snapshot(job['id'])
        self.wait(job)
        self.assertEqual(snapshot['resolved'], {})


if __name__ == '__main__':
    unittest.main()
