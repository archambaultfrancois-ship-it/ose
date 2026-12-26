"""Run an exported OSE timeline case against a built plan with the installed ose CLI."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET


def nanoseconds(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,20}', value) or int(value) >= 2**64:
        raise ValueError('Expected unsigned decimal nanoseconds')
    return int(value)


def validate(case, horizon):
    if not isinstance(case, dict) or set(case) != {'version', 'duration_ns', 'checks', 'pause'} or type(case['version']) is not int or case['version'] != 1:
        raise ValueError('Expected a version 1 timeline case')
    if not horizon or nanoseconds(case['duration_ns']) != horizon:
        raise ValueError('Case duration must match the simulation')
    checks = case['checks']
    if not isinstance(checks, list) or len(checks) > 32:
        raise ValueError('Expected up to 32 checks')
    pause = case['pause']
    if pause is not None:
        if not isinstance(pause, dict) or set(pause) != {'component', 'from_ns', 'until_ns'}:
            raise ValueError('Invalid suspension')
        if not isinstance(pause['component'], str) or not re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*', pause['component']):
            raise ValueError('Choose a single component to suspend')
        if not 0 <= nanoseconds(pause['from_ns']) < nanoseconds(pause['until_ns']) < horizon:
            raise ValueError('Suspension must end before the simulation horizon')
    elif not checks:
        raise ValueError('Choose a suspension or add a check')
    for check in checks:
        common = {'topic', 'from_ns', 'until_ns', 'kind', 'limit'}
        if not isinstance(check, dict) or not isinstance(check.get('topic'), str) or not check['topic'] or len(check['topic']) > 1024:
            raise ValueError('Choose a publication topic')
        if check.get('kind') == 'read':
            common.add('reader')
            if not isinstance(check.get('reader'), str) or not check['reader'] or len(check['reader']) > 256:
                raise ValueError('Choose a reader')
        if set(check) != common or check['kind'] not in ('count', 'silence', 'read'):
            raise ValueError('Unknown assertion or fields')
        if not nanoseconds(check['from_ns']) < nanoseconds(check['until_ns']) <= horizon:
            raise ValueError('Expected a nonempty window within the simulation')
        nanoseconds(check['limit'])


def controls(case):
    pause = case['pause']
    if pause is None:
        return []
    # A breakpoint keeps virtual time moving even if the only timer is disabled.
    start, end = nanoseconds(pause['from_ns']), nanoseconds(pause['until_ns'])
    horizon = nanoseconds(case['duration_ns'])
    commands = [f'break-time {horizon}ns']
    if start:
        commands.append(f'step {start}ns')
    commands.extend([f"component disable {pause['component']}", f'step {end-start}ns',
                     f"component enable {pause['component']}", f'step {horizon-end}ns'])
    return [arg for command in commands for arg in ('--command', command)]


def evaluate(case, trace):
    publications, reads, changes = {}, {}, []
    last = -1
    topics = {check['topic'] for check in case['checks']}
    readers = {check['reader'] for check in case['checks'] if check['kind'] == 'read'}
    with trace.open() as stream:
        for line, row in enumerate(stream, 1):
            event = json.loads(row)
            time = event['time_ns']
            if time < last:
                raise ValueError(f'Trace time regressed at line {line}')
            last = time
            kind = event['event']
            if kind == 'publication' and event['topic'] in topics:
                publications.setdefault(event['topic'], []).append((time, line, event['id']))
            elif kind == 'component_state':
                changes.append((time, event['component'], event['enabled']))
            elif kind == 'tick' and event['component'] in readers:
                for handle in event['inputs'].values():
                    if handle is not None:
                        reads.setdefault((handle, event['component']), time)
            elif (kind == 'input_operation' and event['component'] in readers
                  and event['operation'] in ('get', 'pull') and 'handle' in event):
                reads.setdefault((event['handle'], event['component']), time)
    if last < 0 or last != nanoseconds(case['duration_ns']) or event['event'] != 'stop' or event['reason'] != 'duration':
        raise ValueError('Incomplete trace: the requested horizon was not reached')
    pause = case['pause']
    if pause and changes != [(nanoseconds(pause[key]), pause['component'], enabled)
                             for key, enabled in [('from_ns', False), ('until_ns', True)]]:
        raise ValueError(f'Suspension was not applied at the requested instants: {changes}')

    results = []
    for check in case['checks']:
        topic, kind = check['topic'], check['kind']
        start, end, limit = (nanoseconds(check[key]) for key in ('from_ns', 'until_ns', 'limit'))
        messages = [row for row in publications.get(topic, ()) if start <= row[0] < end]
        passed, witness = True, None
        if kind == 'count':
            passed = len(messages) == limit
            if len(messages) > limit:
                witness = messages[limit][1]
            detail = f'Expected {limit} publications, observed {len(messages)}'
        elif kind == 'silence':
            previous, longest = start, 0
            for at, line, _ in messages + [(end, None, None)]:
                if at - previous > longest:
                    longest = at - previous
                    witness = line
                previous = at
            passed = bool(messages) and longest <= limit
            detail = f'Longest silence {longest} ns, limit {limit} ns, {len(messages)} publications'
        else:
            passed = bool(messages)
            detail = f"{len(messages)} publications read by {check['reader']} within {limit} ns"
            if not messages:
                detail = 'No triggering publication'
            for at, line, identity in messages:
                read = reads.get((identity, check['reader']))
                if read is None or read > at + limit:
                    passed, witness = False, line
                    observed = 'no observed read' if read is None else f'read at {read} ns'
                    detail = f"{identity} at {at} ns: {check['reader']} deadline {at+limit} ns, {observed}"
                    if read is None and at + limit >= last:
                        detail += ' (simulation ends before deadline is covered)'
                    break
        results.append(dict(passed=passed, detail=detail, line=witness if not passed else None))
    return results


def junit(results, path):
    suite = ET.Element('testsuite', name='OSE timeline', tests=str(len(results)),
                       failures=str(sum(not result['passed'] for result in results)))
    for i, result in enumerate(results, 1):
        item = ET.SubElement(suite, 'testcase', name=f"Check {i}")
        ET.SubElement(item, 'system-out' if result['passed'] else 'failure').text = result['detail']
    ET.ElementTree(suite).write(path, encoding='utf-8', xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case', type=Path)
    parser.add_argument('--plan', type=Path, default=Path('build/plan.json'))
    parser.add_argument('--junit', type=Path)
    args = parser.parse_args()
    case = json.loads(args.case.read_text())
    if not isinstance(case, dict):
        raise ValueError('Expected a JSON case')
    horizon = nanoseconds(case.get('duration_ns'))
    validate(case, horizon)
    with tempfile.TemporaryDirectory() as temporary:
        trace = Path(temporary) / 'trace.jsonl'
        subprocess.run(['ose', 'run', '--plan', str(args.plan), '--mode', 'simulated',
                        '--duration', f'{horizon // 10**9}.{horizon % 10**9:09d}',
                        '--trace', str(trace), *controls(case)], check=True)
        results = evaluate(case, trace)
    if args.junit:
        junit(results, args.junit)
    for result in results:
        print('PASS' if result['passed'] else 'FAIL', result['detail'])
    return int(any(not item['passed'] for item in results))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, OSError, subprocess.SubprocessError) as error:
        print(f'Timeline case: {error}', file=sys.stderr)
        sys.exit(2)
