import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from ose_editor.project import Project


ROOT = Path(__file__).resolve().parents[2]


class StarterTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.project = Project(self.root, create=True)
        self.addCleanup(self.project.close)

    def prepare(self, **choices):
        return self.project.prepare(dict(action='initialize_project', **choices), self.project.revision)

    def test_mixed_example_preview_undo_save_and_reopen(self):
        initial = self.project.snapshot()
        self.assertEqual(set(self.project.projection()['starter_languages']), {'python', 'c', 'rust', 'java', 'ada'})
        preview = self.prepare(preset='example', producer='java', receiver='ada')
        files = {'model.json', 'deployment.json', 'schemas/tick.sdl', 'components/producer/Producer.java',
                 'components/receiver/receiver_handler.ads', 'components/receiver/receiver_handler.adb'}
        self.assertEqual({change['file'] for change in preview['changes']}, files)
        self.assertEqual(self.project.snapshot(), initial)
        self.assertFalse(any((self.root / file).exists() for file in files))
        state = self.project.apply(preview['id'], self.project.revision)
        self.assertEqual(state['starter_languages'], {})
        self.assertEqual(state['documents']['components/producer/Producer.java']['format'], 'text')
        self.assertFalse(state['diagnostics'])
        self.project.undo(self.project.revision)
        self.assertEqual(self.project.snapshot(), initial)
        self.project.undo(self.project.revision, redo=True)
        self.project.save(self.project.revision)

        deployment = json.loads((self.root / 'deployment.json').read_text())
        self.assertEqual(deployment['components']['producer']['container']['class'], 'Producer')
        self.assertEqual(deployment['components']['receiver']['container']['unit'], 'receiver_handler')
        self.project.close()
        reopened = Project(self.root)
        self.addCleanup(reopened.close)
        state = reopened.projection()
        self.assertEqual(set(state['documents']), files)
        self.assertEqual(state['starter_commands'][0], 'ose build')

    def test_blank_starter_creates_schema_and_rejects_reinitializing(self):
        with self.assertRaisesRegex(ValueError, 'supported language'):
            self.prepare(preset='example', producer='python', receiver='invalid')
        preview = self.prepare(preset='blank')
        state = self.project.apply(preview['id'], self.project.revision)
        self.assertEqual(state['documents']['model.json']['value']['components'], {})
        self.assertIn('schemas/tick.sdl', state['documents'])
        self.assertIsNone(state['starter_commands'])
        with self.assertRaisesRegex(ValueError, 'new model and deployment'):
            self.prepare(preset='blank')

    @unittest.skipUnless(shutil.which('cc'), 'requires a C compiler')
    def test_c_receiver_processes_multiple_python_ticks(self):
        from ose.modeling.compiler import build
        preview = self.prepare(preset='example', producer='python', receiver='c')
        self.project.apply(preview['id'], self.project.revision)
        self.project.save(self.project.revision)
        plan = build(self.root / 'model.json', self.root / 'deployment.json', ROOT / 'sdl', self.root / 'build')
        result = subprocess.run([sys.executable, '-m', 'ose.cli', 'run', '--plan', str(plan),
                                 '--mode', 'simulated', '--duration', '1.6'],
                                cwd=self.root, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        for count in range(1, 4):
            self.assertIn(f'Tick {count}', result.stderr)
