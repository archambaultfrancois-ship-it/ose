"""Portable timeline checks operate on public logical trace events only."""
import json
from pathlib import Path
import tempfile
import unittest

from ose_editor.timeline_case import evaluate, validate


class TimelineCaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.trace = Path(temp.name) / 'trace.jsonl'
        self.rows = [
            dict(time_ns=0, event='start'),
            dict(time_ns=10, event='publication', id='a:1:1', topic='a.out', app_id=2),
            dict(time_ns=15, event='publication', id='a:2:1', topic='a.out', app_id=2),
            dict(time_ns=20, event='input_operation', operation='pull', component='b', handle='a:1:1'),
            dict(time_ns=20, event='tick', component='c', inputs={'port': 'a:2:1'}),
            dict(time_ns=30, event='stop', reason='duration'),
        ]
        self.rule = dict(topic='a.out', kind='count', from_ns='10', until_ns='15', limit='1')

    def check_rules(self, *rules):
        case = dict(version=1, duration_ns='30', checks=list(rules), pause=None)
        validate(case, 30)
        self.trace.write_text(''.join(json.dumps(row) + '\n' for row in self.rows))
        return evaluate(case, self.trace)

    def test_silence_includes_edges_and_requires_a_publication(self):
        gap = dict(self.rule, kind='silence', limit='10', from_ns='0', until_ns='25')
        results = self.check_rules(self.rule, gap, dict(gap, until_ns='26'), dict(gap, from_ns='16'))
        self.assertEqual([item['passed'] for item in results], [True, True, False, False])
        self.assertIn('11 ns', results[2]['detail'])

    def test_delayed_pull_and_push_match_by_engine_identity_with_an_inclusive_deadline(self):
        read = dict(self.rule, kind='read', reader='b', limit='10')
        checks = self.check_rules(read, dict(read, limit='9'), dict(read, reader='c'),
                                  dict(read, reader='c', from_ns='15', until_ns='16', limit='5'))
        self.assertEqual([item['passed'] for item in checks], [True, False, False, True])
        self.assertEqual(checks[1]['line'], 2)
        self.assertIn('a:1:1', checks[1]['detail'])
        self.assertIn('no observed read', checks[2]['detail'])

    def test_incomplete_execution_and_invalid_windows_cannot_pass(self):
        with self.assertRaises(ValueError):
            self.check_rules(dict(self.rule, until_ns='10'))
        self.rows.pop()
        with self.assertRaisesRegex(ValueError, 'Incomplete'):
            self.check_rules(self.rule)
