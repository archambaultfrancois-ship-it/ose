"""Test a standalone Thermal Workshop source tree using an OSE installer."""
import argparse
from collections import Counter
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile


CELLS = range(1, 5)
ANALYSES = {f'cell_{cell}.analyzer:analysis': cell for cell in CELLS}
STAGES = ('plant:frame', 'analyzer:analysis', 'controller:command', 'actuator:applied')


@contextmanager
def scenario(title, summary):
    print(f'\n{title}', flush=True)
    lines = [f'### {title}', '']

    def report(message):
        print(message, flush=True)
        lines.append(message)

    try:
        yield report
    except Exception as error:
        report(f'❌ {error}')
        raise
    else:
        report('✅ Passed')
    finally:
        if summary:
            with summary.open('a') as stream:
                stream.write('\n'.join(lines) + '\n\n')


def check_chain(trace, reference):
    publications = Counter()
    with trace.open() as stream:
        for line in stream:
            event = json.loads(line)
            if event['event'] == 'publication':
                publications[event['topic'], event.get('app_id')] += 1
    for cell in CELLS:
        frames = [seq for topic, seq in publications if topic == f'cell_{cell}.plant:frame']
        if not frames:
            raise AssertionError(f'Cell {cell}: no sensor frames')
        for sequence in frames:
            if sequence is None:
                raise AssertionError(f'Cell {cell}: sensor frame missing its application ID')
            for stage in STAGES:
                count = publications[f'cell_{cell}.{stage}', sequence]
                if count != 1:
                    raise AssertionError(f'Cell {cell}, sequence {sequence}: expected one {stage}, got {count}')
    published = Counter({key: count for key, count in publications.items() if key[0] in ANALYSES})
    if published != Counter(reference.keys()):
        raise AssertionError('Reference PCAPNG does not match the analyses published in the trace')


def compare_messages(expected, actual, *, timestamps):
    if actual.keys() != expected.keys():
        raise AssertionError(f'Missing {expected.keys() - actual.keys()}, extra {actual.keys() - expected.keys()}')
    for key in expected:
        if actual[key][0] != expected[key][0]:
            raise AssertionError(f'Decoded payload changed for {key}')
        if timestamps and actual[key][1:] != expected[key][1:]:
            raise AssertionError(f'Virtual timestamps changed for {key}')


def read_capture(ose, path, *, topics=()):
    with path.open('rb') as stream:
        if stream.read(4) != bytes.fromhex('0a0d0d0a'):
            raise AssertionError(f'{path.name}: missing PCAPNG section header')
    inspect = ('app', 'record', 'inspect', path, '--format', 'json')
    for topic in topics:
        inspect += ('--topic', topic)
    summary = json.loads(ose(*inspect, '--check', '--summary', output=True))
    rows = ose(*inspect, '--full', output=True).splitlines()
    records = [json.loads(row) for row in rows]
    counts = Counter(record['topic'] for record in records)
    if (summary['valid'] is not True or summary['message_count'] != len(rows)
            or Counter(summary['message_count_by_topic']) != counts):
        raise AssertionError(f'Capture summary disagrees with decoded messages: {summary}')
    return records


def index_analyses(records):
    messages = {}
    for record in records:
        topic = record['topic']
        fields = record['message']['fields']
        header = fields['header']['fields']
        sequence = header['sequence']
        key = (topic, sequence)
        if topic not in ANALYSES or header['cell'] != ANALYSES[topic] or key in messages:
            raise AssertionError(f'Unexpected topic, cell or duplicate sequence: {key}, {header}')
        if (record['root_type'] != 'Analysis' or fields['sample_count'] <= 0
                or record['metadata']['ose.app_id'] != str(sequence)):
            raise AssertionError(f'Invalid analysis or application ID: {key}')
        messages[key] = (record['message'], record['publish_time_ns'], record['log_time_ns'])
    return messages


def check_reports(records):
    if len(records) < 2:
        raise AssertionError(f'Expected recurring fleet reports, got {len(records)}')
    for record in records:
        if record['topic'] != 'supervision.fusion:report' or record['root_type'] != 'FleetReport':
            raise AssertionError(f"Unexpected fleet report: {record['topic']}")
    cells = records[-1]['message']['fields']['cells']
    inventory = sorted(item['fields']['header']['fields']['cell'] for item in cells)
    if inventory != [1, 3, 4]:
        raise AssertionError(f'Expected cells 1, 3 and 4 in the last report, got {inventory}')


def check(bundle, sources, summary=None):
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

        model = ('--model', 'model.json', '--deployment', 'deployment.json')
        ose('validate', *model)
        ose('build', *model, '--build-dir', 'build')

        def simulate(report, *args):
            command = (*args, '--plan', 'build/plan.json', '--mode', 'simulated', '--duration', '2')
            report(f"`{shlex.join(['ose', *command])}`\n")
            status = json.loads(ose(*command, output=True))
            if status['stop_reason'] != 'duration' or status['time_ns'] != 2_000_000_000:
                raise AssertionError(f'Simulation stopped at {status["time_ns"]}: {status["stop_reason"]}')
            return status

        with scenario('1. Follow sensor frames through the Python/C control chain', summary) as report:
            baseline = simulate(report, 'run', '--workers', '1', '--trace', 'simulation.jsonl',
                                '--record', 'cell_*.plant:frame', '--record', 'cell_*.analyzer:analysis',
                                '--record-file', 'reference.pcapng')
            reference = index_analyses(read_capture(ose, app / 'reference.pcapng', topics=ANALYSES))
            check_chain(app / 'simulation.jsonl', reference)
            report(f'{len(reference)} analyses across four cells. Application IDs reach the actuators.')

        with scenario('2. Filter a PCAPNG by topic and message content', summary) as report:
            clause = 'cell_[12].analyzer:analysis, header.sequence >= 3 && header.sequence <= 5'
            parallel = simulate(report, 'run', '--workers', '4', '--record', clause,
                                '--record-file', 'filtered.pcapng')
            filtered = index_analyses(read_capture(ose, app / 'filtered.pcapng'))
            expected = {}
            for topic, cell in ANALYSES.items():
                for sequence in range(2, 7):
                    key = (topic, sequence)
                    if key not in reference:
                        raise AssertionError(f'Reference capture missing {topic}, sequence {sequence}')
                    if cell in (1, 2) and 3 <= sequence <= 5:
                        expected[key] = reference[key]
            compare_messages(expected, filtered, timestamps=True)
            report('Cells 1 and 2, sequences 3–5. All six payloads and timestamps match.')

        with scenario('3. Compare deterministic execution with 1 and 4 workers', summary) as report:
            if baseline['trace_sha256'] != parallel['trace_sha256']:
                raise AssertionError(f"Trace mismatch: {baseline['trace_sha256']} vs {parallel['trace_sha256']}")
            report(f"Both simulations produced the same logical trace `{baseline['trace_sha256']}`.")

        with scenario('4. Replay recorded sensor frames with the plants disabled', summary) as report:
            options = []
            for cell in CELLS:
                topic = f'cell_{cell}.plant:frame'
                options.extend(['--map', f'{topic}={topic}', '--disable-component', f'cell_{cell}.plant'])
            simulate(report, 'replay', 'reference.pcapng', *options,
                     '--record', 'cell_*.analyzer:analysis', '--record-file', 'replayed.pcapng')
            replayed = index_analyses(read_capture(ose, app / 'replayed.pcapng'))
            # Replay shifts the first recorded publication to virtual time zero.
            compare_messages(reference, replayed, timestamps=False)
            report(f'All {len(reference)} analyses reproduced from the recorded sensor inputs.')

        with scenario('5. Keep supervision running without cell 2', summary) as report:
            simulate(report, 'run', '--disable-component', 'cell_2.plant',
                     '--record', 'supervision.fusion:report', '--record-file', 'degraded.pcapng')
            records = read_capture(ose, app / 'degraded.pcapng')
            check_reports(records)
            report(f'{len(records)} fleet reports. The last report contains cells 1, 3 and 4.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('thermal_sources', type=Path)
    parser.add_argument('--summary', type=Path, help='append scenario results to a Markdown file')
    args = parser.parse_args()
    check(args.bundle.resolve(), args.thermal_sources.resolve(), args.summary)
