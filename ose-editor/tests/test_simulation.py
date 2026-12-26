"""Editor simulation through the same HTTP and CLI entry points used in the UI."""
from contextlib import ExitStack
from unittest.mock import patch
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

from fastapi.testclient import TestClient

from ose_editor.api import create_app
from ose_editor.project import Project


ROOT = Path(__file__).resolve().parents[2]


class SimulationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = Project(self.root, create=True)
        self.addCleanup(self.project.close)
        preview = self.project.prepare(dict(action='initialize_project', preset='example',
                                            producer='python', receiver='python'), self.project.revision)
        self.project.apply(preview['id'], self.project.revision)
        self.server = ExitStack()
        self.addCleanup(self.server.close)
        self.client = self.server.enter_context(TestClient(
            create_app(self.project, ROOT / 'sdl'), base_url='http://127.0.0.1'))

    def start(self, duration=1.6):
        return self.client.post('/api/v1/simulation', json=dict(
            revision=self.project.revision, deployment='deployment.json', duration=duration))

    def wait(self, predicate):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            response = self.client.get('/api/v1/simulation')
            self.assertEqual(response.status_code, 200, response.text)
            run = response.json()
            if predicate(run):
                return run
            time.sleep(.05)
        self.fail(f'Simulation did not reach expected state: {run}')

    def test_runs_saved_example_archives_trace_and_can_run_again(self):
        self.assertEqual(self.start().status_code, 409)
        self.project.save(self.project.revision)
        saved = self.project.revision
        model = self.root / 'model.json'
        original = model.read_text()
        model.write_text(original + '\n')
        self.assertEqual(self.start().status_code, 409)
        model.write_text(original)

        response = self.start()
        self.assertEqual(response.status_code, 202, response.text)
        finished = self.wait(lambda run: run['state'] in ('finished', 'failed'))
        self.assertEqual(finished['state'], 'finished', finished)
        self.assertEqual(finished['revision'], saved)
        self.assertEqual(finished['result']['publications'], 3)
        self.assertIn('Tick 3', finished['log'])
        self.assertFalse((self.root / 'build').exists())
        url = f"/api/v1/simulation/{finished['id']}/trace"
        trace = self.client.get(url)
        self.assertEqual(trace.status_code, 200)
        self.assertIn('"event":"stop"', trace.text.replace(' ', ''))
        rerun = self.start(.6)
        self.assertEqual(rerun.status_code, 202, rerun.text)
        self.assertNotEqual(rerun.json()['id'], finished['id'])
        self.wait(lambda run: run['state'] in ('finished', 'failed'))
        self.assertEqual(self.client.get(url).content, trace.content)

    def test_inspect_recorded_publication_and_reject_ambiguous_matches(self):
        self.project.save(self.project.revision)
        url = '/api/v1/simulation'
        request = dict(revision=self.project.revision, deployment='deployment.json', duration=1.6)
        for topics in ('*', ['../file'], ['out, field > 1'], ['']):
            self.assertEqual(self.client.post(url, json=dict(request, topics=topics)).status_code, 422)
        response = self.client.post(url, json=dict(request, topics=['producer.out']))
        self.assertEqual(response.status_code, 202, response.text)
        run = self.wait(lambda run: run['state'] in ('finished', 'failed'))
        self.assertEqual(run['state'], 'finished', run)
        self.assertTrue(run['capture'])
        base = f"{url}/{run['id']}"
        self.assertEqual(self.client.get(base + '/capture').content[:4], bytes.fromhex('0a0d0d0a'))
        trace = self.client.get(base + '/trace').text.splitlines()
        line = next(i for i, row in enumerate(trace, 1) if json.loads(row)['event'] == 'publication')
        self.assertEqual(self.client.get(base + '/publication/1').status_code, 422)
        item = self.client.get(f'{base}/publication/{line}')
        self.assertEqual(item.status_code, 200, item.text)
        self.assertEqual(item.json()['status'], 'matched', item.text)
        self.assertTrue(item.json()['message']['fields'])
        with patch('ose_editor.simulation.subprocess.run') as inspect:
            inspect.return_value.returncode = 0
            inspect.return_value.stdout = b'{}\n{}\n'
            self.assertEqual(self.client.get(f'{base}/publication/{line}').json(), {'status': 'ambiguous'})
            inspect.return_value.stdout = b''
            self.assertEqual(self.client.get(f'{base}/publication/{line}').json(), {'status': 'unrecorded'})
        self.assertEqual(self.client.get('/api/v1/simulation/invalid/capture').status_code, 404)

    def test_timeline_case_pauses_then_resumes_and_reports_a_counterexample(self):
        self.project.save(self.project.revision)
        url = '/api/v1/simulation'
        pause = dict(component='producer', from_ns='600000000', until_ns='1100000000')
        check = dict(kind='count', topic='producer.out', limit='0',
                     from_ns='600000000', until_ns='1100000000')
        case = dict(version=1, duration_ns='2200000000', pause=pause, checks=[
            check, dict(check, from_ns='0', until_ns='600000000'),
            dict(check, from_ns='1100000000', until_ns='2200000000', kind='read', reader='receiver', limit='0')])
        request = dict(revision=self.project.revision, deployment='deployment.json', duration=2.2, case=case)
        response = self.client.post(url, json=request)
        self.assertEqual(response.status_code, 202, response.text)
        run = self.wait(lambda run: run['state'] in ('finished', 'failed'))
        self.assertEqual(run['state'], 'finished', run)
        base = f"{url}/{run['id']}"
        checks = run['result']['checks']
        self.assertEqual([x['passed'] for x in checks], [True, False, True], checks)
        self.assertIn('publication', self.client.get(base+'/trace').text.splitlines()[checks[1]['line'] - 1])
        self.assertIn('failures="1"', self.client.get(base+'/junit').text)
        self.assertIn('def evaluate', self.client.get(url+'/runner').text)
        pause['component'] = 'producer receiver'
        self.assertEqual(self.client.post(url, json=request).status_code, 422)

    def test_stop_reaps_a_blocked_callback_and_releases_save(self):
        source = self.project.prepare(dict(action='source', file='components/producer/handler.py', text=(
            'import os, time\nfrom pathlib import Path\n'
            'def on_clock(ctx, input):\n'
            '    Path("callback.pid").write_text(str(os.getpid()))\n'
            '    time.sleep(30)\n')), self.project.revision)
        self.project.apply(source['id'], self.project.revision)
        self.project.save(self.project.revision)
        saved = self.project.saved_revision
        response = self.start(5)
        self.assertEqual(response.status_code, 202, response.text)
        marker = self.root / 'callback.pid'
        running = self.wait(lambda run: marker.exists() or run['state'] == 'failed')
        self.assertEqual(running['state'], 'running', running)
        pid = int(marker.read_text())
        self.assertEqual(self.start().status_code, 409)
        self.assertEqual(self.client.get(f"/api/v1/simulation/{running['id']}/trace").status_code, 409)
        handler = self.project.document('components/producer/handler.py')
        draft = self.project.prepare(dict(action='source', file='components/producer/handler.py',
                                          text=handler.text + '\n# Next run\n'), self.project.revision)
        self.project.apply(draft['id'], self.project.revision)
        self.assertNotEqual(self.project.revision, saved)
        self.assertEqual(self.client.get('/api/v1/simulation').json()['revision'], saved)
        self.assertNotIn(b'# Next run', handler.path.read_bytes())
        self.assertEqual(self.client.post('/api/v1/save', json={'revision': self.project.revision}).status_code, 409)
        stopped = self.client.delete(f"/api/v1/simulation/{running['id']}")
        self.assertEqual(stopped.status_code, 200)
        self.wait(lambda run: run['state'] == 'stopped')
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertEqual(self.client.post('/api/v1/save', json={'revision': self.project.revision}).status_code, 200)
        self.assertIn(b'# Next run', handler.path.read_bytes())

    def test_rejects_invalid_duration_revision_and_deployment_without_starting(self):
        self.project.save(self.project.revision)
        for duration in (None, True, 0, -1, '1', 1e30):
            with self.subTest(duration=duration):
                self.assertEqual(self.start(duration).status_code, 422)
        response = self.client.post('/api/v1/simulation', json=dict(
            revision='outdated', deployment='deployment.json', duration=1))
        self.assertEqual(response.status_code, 409)
        response = self.client.post('/api/v1/simulation', json=dict(
            revision=self.project.revision, deployment='unregistered.json', duration=1))
        self.assertEqual(response.status_code, 422)
        preview = self.project.prepare(dict(action='set', file='deployment.json',
                                            path=['execution'], literal='"distributed"'), self.project.revision)
        self.project.apply(preview['id'], self.project.revision)
        self.project.save(self.project.revision)
        self.assertEqual(self.start().status_code, 422)
        self.assertIsNone(self.client.get('/api/v1/simulation').json())
        self.assertFalse((self.root / '.ose-editor/simulations').exists())

    def test_editor_shutdown_reaps_build_and_releases_project(self):
        spec = [[sys.executable, '-c',
                 'import os, time; from pathlib import Path; '
                 'Path("build.pid").write_text(str(os.getpid())); time.sleep(30)']]
        preview = self.project.prepare(dict(action='set', file='deployment.json',
                                            path=['components', 'producer', 'build'], literal=json.dumps(spec)),
                                       self.project.revision)
        self.project.apply(preview['id'], self.project.revision)
        self.project.save(self.project.revision)
        self.assertEqual(self.start().status_code, 202)
        marker = self.root / 'build.pid'
        run = self.wait(lambda run: marker.exists() or run['state'] == 'failed')
        self.assertEqual(run['state'], 'building', run)
        pid = int(marker.read_text())
        self.server.close()
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        reopened = Project(self.root)
        reopened.close()

    def test_build_error_keeps_diagnostics_and_creates_no_trace(self):
        spec = [[sys.executable, '-c', 'import sys; sys.stderr.write("Broken build input\\n"); sys.exit(7)']]
        preview = self.project.prepare(dict(action='set', file='deployment.json',
                                            path=['components', 'producer', 'build'], literal=json.dumps(spec)),
                                       self.project.revision)
        self.project.apply(preview['id'], self.project.revision)
        self.project.save(self.project.revision)
        self.assertEqual(self.start().status_code, 202)
        failed = self.wait(lambda run: run['state'] in ('failed', 'finished'))
        self.assertEqual(failed['state'], 'failed', failed)
        self.assertIn('Build failed', failed['error'])
        self.assertIn('Broken build input', failed['log'])
        self.assertFalse(failed['trace'])
