"""Test a standalone Thermal Workshop source tree using an OSE installer."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


TOPICS = {f'cell_{cell}.analyzer:analysis': cell for cell in range(1, 5)}


def read_capture(ose, path):
    with path.open('rb') as stream:
        if stream.read(4) != bytes.fromhex('0a0d0d0a'):
            raise AssertionError(f'{path.name}: missing PCAPNG section header')
    inspect = ('app', 'record', 'inspect', path, '--format', 'json')
    summary = json.loads(ose(*inspect, '--check', '--summary', output=True))
    rows = ose(*inspect, '--full', output=True).splitlines()
    messages = {}
    counts = Counter()
    for line in rows:
        record = json.loads(line)
        topic = record['topic']
        fields = record['message']['fields']
        header = fields['header']['fields']
        sequence = header['sequence']
        key = (topic, sequence)
        if topic not in TOPICS or header['cell'] != TOPICS[topic] or key in messages:
            raise AssertionError(f'Unexpected topic, cell or duplicate sequence: {key}, {header}')
        if (record['root_type'] != 'Analysis' or fields['sample_count'] <= 0
                or record['metadata']['ose.app_id'] != str(sequence)):
            raise AssertionError(f'Invalid analysis or application ID: {key}')
        messages[key] = (record['message'], record['publish_time_ns'], record['log_time_ns'])
        counts[topic] += 1
    if (summary['valid'] is not True or summary['message_count'] != len(rows)
            or Counter(summary['message_count_by_topic']) != counts):
        raise AssertionError(f'Capture summary disagrees with decoded messages: {summary}')
    return messages


def check(bundle, sources):
    with tempfile.TemporaryDirectory(prefix='thermal-acceptance-') as temporary:
        root = Path(temporary)
        app = root / 'thermal-workshop'
        app.mkdir()
        for filename in ('model.json', 'deployment.json'):
            shutil.copyfile(sources / filename, app / filename)
        for directory in ('components', 'schemas', 'subsystems'):
            shutil.copytree(sources / directory, app / directory,
                            ignore=shutil.ignore_patterns('__pycache__', 'build', '*.pyc'))
        prefix, commands = root / 'sdk', root / 'bin'
        env = {name: os.environ[name] for name in ('PATH', 'TMPDIR', 'PREFIX', 'LANG') if name in os.environ}
        if sys.platform == 'android' and 'LD_PRELOAD' in os.environ:
            # Termux needs its exec shim to launch shell utilities from the app directory.
            env['LD_PRELOAD'] = os.environ['LD_PRELOAD']
        env.update(HOME=str(root), PYTHONDONTWRITEBYTECODE='1', PIP_NO_INDEX='1')
        subprocess.run(['sh', bundle, '--prefix', prefix, '--bin-dir', commands, '--offline',
                        '--profile', 'sdk', '--languages', 'python,c', '--features', 'none'],
                       cwd=root, env=env, check=True, timeout=240)

        def ose(*args, output=False):
            return subprocess.run([commands / 'ose', *args], cwd=app, env=env, check=True,
                                  text=True, stdout=subprocess.PIPE if output else None, timeout=180).stdout

        build = root / 'build'
        model = ('--model', 'model.json', '--deployment', 'deployment.json')
        ose('validate', *model)
        ose('build', *model, '--build-dir', build)

        def capture(name, clause, *options):
            path = root / f'{name}.pcapng'
            ose('run', '--plan', build / 'plan.json', '--mode', 'simulated', '--duration', '2',
                '--record', clause, '--record-file', path, *options)
            status = json.loads((build / 'last-status.json').read_text())
            if status['stop_reason'] != 'duration' or status['time_ns'] != 2_000_000_000:
                raise AssertionError(f'{name}: simulation stopped at {status["time_ns"]}: {status["stop_reason"]}')
            return read_capture(ose, path)

        trace = root / 'simulation.jsonl'
        reference = capture('all-analyses', 'cell_*.analyzer:analysis', '--trace', trace)
        publications = Counter()
        with trace.open() as stream:
            for line in stream:
                event = json.loads(line)
                if event['event'] == 'publication' and event['topic'] in TOPICS:
                    publications[event['topic'], event['app_id']] += 1
        if publications != Counter(reference.keys()):
            raise AssertionError('Reference PCAPNG does not match the analyses published in the trace')
        for topic in TOPICS:
            for sequence in range(2, 7):
                if (topic, sequence) not in reference:
                    raise AssertionError(f'Reference capture missing {topic}, sequence {sequence}')

        filtered = capture('filtered', 'cell_[12].analyzer:analysis, header.sequence >= 3 && header.sequence <= 5')
        expected = {key: value for key, value in reference.items()
                    if TOPICS[key[0]] in (1, 2) and 3 <= key[1] <= 5}
        if filtered.keys() != expected.keys():
            raise AssertionError(f'Missing {expected.keys() - filtered.keys()}, extra {filtered.keys() - expected.keys()}')
        for key in expected:
            if filtered[key] != expected[key]:
                raise AssertionError(f'Decoded payload or virtual timestamps changed for {key}')
        print(f'Passed: {len(reference)} reference analyses, {len(filtered)} exact filtered PCAPNG messages.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('thermal_sources', type=Path)
    args = parser.parse_args()
    check(args.bundle.resolve(), args.thermal_sources.resolve())
