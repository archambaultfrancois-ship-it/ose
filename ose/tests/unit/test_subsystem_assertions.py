import unittest
from ose.subsystems.assertions import evaluate, validate


class SubsystemAssertionTests(unittest.TestCase):
    def check(self, assertion, records):
        return evaluate(dict(version=1, assertions=[dict(output='out', **assertion)]),
                        records, ['out'], 1)[0]['passed']

    def test_silence_windows_and_boundaries(self):
        records = [dict(output='out', time_ns=200000000, value={'value': 90})]
        self.assertTrue(self.check({'until': .2, 'count': 0}, records))
        self.assertFalse(self.check({'until': .3, 'count': 0}, records))
        self.assertTrue(self.check({'from': .2, 'count': 1}, records))

    def test_order_partial_values_and_numeric_tolerance(self):
        records = [dict(output='out', time_ns=i, value={'value': v, 'id': i})
                   for i, v in enumerate([1.001, 2])]
        self.assertTrue(self.check({'sequence': [{'value': 1}, {'value': 2}], 'tolerance': .01}, records))
        self.assertFalse(self.check({'sequence': [{'value': 2}, {'value': 1}]}, records))
        self.assertTrue(self.check({'value': {'id': 1}, 'count': 1}, records))
        self.assertFalse(self.check({'value': {'value': 99}}, records))

    def test_invalid_or_vacuous_assertions_fail_preflight(self):
        for assertion in ({}, {'count': True}, {'from': .8, 'until': .2, 'count': 0},
                          {'count': 1, 'min_count': 0}, {'sequence': {}, 'count': 1},
                          {'tolerance': float('nan'), 'count': 1},
                          {'min_count': 2, 'max_count': 1}):
            with self.subTest(assertion=assertion), self.assertRaises(ValueError):
                validate(dict(version=1, assertions=[dict(output='out', **assertion)]), ['out'], 1)
        with self.assertRaisesRegex(ValueError, 'nonempty'):
            validate(dict(version=1, assertions=[]), ['out'], 1)

    def response(self, triggers, responses, **overrides):
        assertion = dict(trigger={'input': 'in', 'value': {'high': True}},
                         response={'output': 'alarm', 'value': {'active': True}},
                         within=.05, correlate={'sensor.id': 'sensor_id'})
        assertion.update(overrides)
        document = dict(version=1, assertions=[assertion])
        inputs = [dict(time_ns=at * 1000000, value={'sensor': {'id': sensor}, 'high': high})
                  for at, sensor, high in triggers]
        outputs = [dict(output='alarm', time_ns=at * 1000000, value={'sensor_id': sensor, 'active': active})
                   for at, sensor, active in responses]
        return evaluate(document, outputs, ['alarm'], 1, input_records={'in': inputs})[0]

    def test_responses_match_once_by_key_and_allow_both_time_boundaries(self):
        verdict = self.response([(110, 1, True), (100, 1, True), (120, 2, True), (130, 3, False)],
                                [(100, 1, True), (120, 2, True), (160, 1, True)])
        self.assertTrue(verdict['passed'])
        self.assertEqual((verdict['triggered'], verdict['matched']), (3, 3))

    def test_late_diagnosis_preserves_on_time_matches_for_later_triggers(self):
        verdict = self.response([(100, 1, True), (200, 1, True), (400, 2, True), (970, 3, True)],
                                [(99, 1, True), (130, 1, False), (200, 1, True),
                                 (451, 2, True), (990, 2, True)])
        self.assertFalse(verdict['passed'])
        self.assertEqual(verdict['matched'], 1)
        self.assertEqual(verdict['failures'], [
            dict(status='missing', trigger_time_ns=100000000, deadline_ns=150000000,
                 key={'sensor.id': 1}),
            dict(status='late', trigger_time_ns=400000000, deadline_ns=450000000,
                 key={'sensor.id': 2}, response_time_ns=451000000),
            dict(status='incomplete_window', trigger_time_ns=970000000, deadline_ns=1020000000,
                 key={'sensor.id': 3}),
        ])

    def test_no_trigger_and_invalid_trigger_key_are_failures(self):
        self.assertEqual(self.response([], [])['failures'], [{'status': 'no_trigger'}])
        verdict = self.response([(100, {'bad': 1}, True)], [])
        self.assertEqual(verdict['failures'][0]['status'], 'invalid_trigger_key')

    def test_collected_output_can_trigger_a_response(self):
        assertion = dict(trigger={'output': 'measurement'}, response={'output': 'alarm'},
                         within=.05, correlate={'id': 'id'})
        document = dict(version=1, assertions=[assertion])
        records = [dict(output=output, time_ns=at, value={'id': 42})
                   for output, at in [('alarm', 100), ('measurement', 100)]]
        self.assertTrue(evaluate(document, records, ['measurement', 'alarm'], 1)[0]['passed'])

    def test_malformed_correlation_is_rejected_at_validation(self):
        assertion = dict(trigger={'input': 'in'}, response={'output': 'alarm'},
                         within=.05, correlate={'id': 'id'})
        for overrides in (dict(trigger={'input': 'unavailable'}), dict(trigger={'input': 'in', 'output': 'alarm'}),
                          dict(trigger={'output': 'alarm'}), dict(response={'output': 'unavailable'}),
                          dict(correlate={}), dict(correlate={'sensor..id': 'sensor_id'}), dict(within=0)):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                validate(dict(version=1, assertions=[dict(assertion, **overrides)]), ['alarm'], 1, inputs=['in'])
