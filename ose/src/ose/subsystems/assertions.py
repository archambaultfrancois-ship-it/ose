"""Bounded-window and event-correlated assertions over SDL JSON values."""
from collections import defaultdict, deque
import math

from ose.modeling.model import fields
from ose.timing import seconds_ns


def matches(actual, expected, tolerance=0):
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            key in actual and matches(actual[key], value, tolerance) for key, value in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            matches(a, b, tolerance) for a, b in zip(actual, expected))
    if type(expected) in (int, float) and type(actual) in (int, float):
        return actual == expected or (tolerance > 0 and abs(actual - expected) <= tolerance)
    return type(actual) is type(expected) and actual == expected


def validate_response(assertion, outputs, inputs):
    required = ('trigger', 'response', 'within', 'correlate')
    fields(assertion, required, required)
    trigger, response = assertion['trigger'], assertion['response']
    source = 'input' if isinstance(trigger, dict) and 'input' in trigger else 'output'
    fields(trigger, (source, 'value'), (source,))
    fields(response, ('output', 'value'), ('output',))
    for selector, port, available in ((trigger, source, inputs if source == 'input' else outputs),
                                      (response, 'output', outputs)):
        if not isinstance(selector[port], str) or selector[port] not in available:
            raise ValueError(f'assertion {port} is unavailable: {selector[port]}')
    if trigger.get('output') == response['output']:
        raise ValueError('trigger and response must use distinct collected outputs')
    seconds_ns(assertion['within'], positive=True)
    correlate = assertion['correlate']
    if not isinstance(correlate, dict) or not correlate or any(
        not isinstance(path, str) or not all(path.split('.'))
        for pair in correlate.items() for path in pair
    ):
        raise ValueError('correlate requires a nonempty object mapping trigger to response field paths')


def validate(document, outputs, duration, *, inputs=()):
    fields(document, ('version', 'assertions'), ('version', 'assertions'))
    if document['version'] != 1 or type(document['version']) is not int:
        raise ValueError('expected version 1 expectations')
    if not isinstance(document['assertions'], list) or not document['assertions']:
        raise ValueError('expectations require a nonempty assertions list')
    horizon = seconds_ns(duration, positive=True)
    for assertion in document['assertions']:
        if isinstance(assertion, dict) and 'trigger' in assertion:
            validate_response(assertion, outputs, inputs)
            continue
        fields(assertion, ('output', 'from', 'until', 'count', 'min_count', 'max_count',
                           'value', 'sequence', 'tolerance'), ('output',))
        if assertion['output'] not in outputs:
            raise ValueError(f'assertion output is not collected: {assertion["output"]}')
        start = seconds_ns(assertion.get('from', 0))
        stop = seconds_ns(assertion.get('until', duration))
        if not 0 <= start < stop <= horizon:
            raise ValueError('assertion window must satisfy 0 <= from < until <= duration')
        for key in ('count', 'min_count', 'max_count'):
            if key in assertion and (type(assertion[key]) is not int or assertion[key] < 0):
                raise ValueError(f'{key} must be a nonnegative integer')
        if 'count' in assertion and ('min_count' in assertion or 'max_count' in assertion):
            raise ValueError('count cannot be combined with min_count/max_count')
        if assertion.get('min_count', 0) > assertion.get('max_count', math.inf):
            raise ValueError('min_count exceeds max_count')
        tolerance = assertion.get('tolerance', 0)
        if type(tolerance) not in (int, float) or not math.isfinite(tolerance) or tolerance < 0:
            raise ValueError('tolerance must be finite and nonnegative')
        if 'sequence' in assertion and (not isinstance(assertion['sequence'], list) or
                                        'value' in assertion):
            raise ValueError('sequence must be an array and cannot be combined with value')
        if not any(key in assertion for key in ('count', 'min_count', 'max_count', 'value', 'sequence')):
            raise ValueError('assertion requires a count, value or sequence expectation')


def correlation_key(value, paths):
    key = []
    for path in paths:
        field = value
        for part in path.split('.'):
            if not isinstance(field, dict) or part not in field:
                return None
            field = field[part]
        if type(field) not in (str, bool, int, float) and field is not None:
            return None
        key.append((type(field) is bool, field))
    return tuple(key)


def select_records(records, selector, tolerance=0):
    return (record for record in records
            if 'value' not in selector or matches(record['value'], selector['value'], tolerance))


def evaluate_response(assertion, by_output, input_records, horizon):
    trigger, response = assertion['trigger'], assertion['response']
    source = input_records[trigger['input']] if 'input' in trigger else by_output[trigger['output']]
    pairs = assertion['correlate']
    within = seconds_ns(assertion['within'], positive=True)
    responses = defaultdict(deque)
    for record in select_records(by_output[response['output']], response):
        key = correlation_key(record['value'], pairs.values())
        if key is not None:
            responses[key].append(record['time_ns'])
    skipped = defaultdict(deque)
    failures, pending = [], []
    triggers = sorted(select_records(source, trigger), key=lambda record: record['time_ns'])
    for record in triggers:
        at = record['time_ns']
        key = correlation_key(record['value'], pairs)
        if key is None:
            failures.append(dict(status='invalid_trigger_key', trigger_time_ns=at))
            continue
        deadline = at + within
        candidates = responses[key]
        while candidates and candidates[0] < at:
            skipped[key].append(candidates.popleft())
        if candidates and candidates[0] <= deadline:
            candidates.popleft()
            continue
        failure = dict(status='incomplete_window' if deadline >= horizon else 'missing',
                       trigger_time_ns=at, deadline_ns=deadline,
                       key=dict(zip(pairs, (value for _, value in key))))
        failures.append(failure)
        pending.append((key, failure))

    # Classify late responses only after all on-time matches have been assigned.
    for key, times in skipped.items():
        times.extend(responses[key])
        responses[key] = times
    for key, failure in pending:
        candidates = responses[key]
        while candidates and candidates[0] <= failure['deadline_ns']:
            candidates.popleft()
        if candidates:
            failure.update(status='late', response_time_ns=candidates.popleft())
    if not triggers:
        return dict(passed=False, triggered=0, matched=0, failures=[dict(status='no_trigger')])
    return dict(passed=not failures, triggered=len(triggers),
                matched=len(triggers) - len(failures), failures=failures)


def evaluate(document, records, outputs, duration, *, input_records=None):
    input_records = {} if input_records is None else input_records
    validate(document, outputs, duration, inputs=input_records)
    by_output = {output: [] for output in outputs}
    for record in records:
        if record['output'] in by_output:
            by_output[record['output']].append(record)
    results = []
    for index, assertion in enumerate(document['assertions']):
        if 'trigger' in assertion:
            verdict = evaluate_response(assertion, by_output, input_records, seconds_ns(duration))
            results.append(dict(index=index, expectation=assertion, **verdict))
            continue
        start, stop = seconds_ns(assertion.get('from', 0)), seconds_ns(assertion.get('until', duration))
        observed = [r for r in by_output[assertion['output']] if start <= r['time_ns'] < stop]
        tolerance = assertion.get('tolerance', 0)
        count = sum(1 for _ in select_records(observed, assertion, tolerance))
        lower = assertion.get('count', assertion.get('min_count', 1 if 'value' in assertion else 0))
        upper = assertion.get('count', assertion.get('max_count', math.inf))
        passed = lower <= count <= upper
        if 'sequence' in assertion:
            passed = passed and len(observed) == len(assertion['sequence']) and all(
                matches(record['value'], expected, tolerance)
                for record, expected in zip(observed, assertion['sequence']))
        results.append(dict(index=index, passed=passed, observed=len(observed), matched=count,
                            expectation=assertion))
    return results
