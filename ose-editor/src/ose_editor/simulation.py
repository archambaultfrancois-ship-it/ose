"""Build and run a saved editor project through the OSE CLI."""
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import threading

from ose.timing import seconds_ns

from .json_source import loads
from . import timeline_case
from .project import Conflict


LOG_TAIL = 64 * 1024
ACTIVE = ('building', 'running', 'stopping')


@dataclass
class Run:
    id: str
    directory: Path
    revision: str
    deployment: str
    duration: int | float
    topics: tuple[str, ...] = ()
    case: dict | None = None
    state: str = 'building'
    error: str | None = None
    result: dict | None = None
    stop: threading.Event = field(default_factory=threading.Event)

    @property
    def trace(self):
        return self.directory / 'trace.jsonl'

    def snapshot(self):
        log_path = self.directory / 'log.txt'
        log = ''
        try:
            with log_path.open('rb') as stream:
                start = max(0, stream.seek(0, os.SEEK_END) - LOG_TAIL)
                stream.seek(start)
                log = stream.read(LOG_TAIL).decode('utf-8', errors='replace')
                if start:
                    log = '…\n' + log
        except FileNotFoundError:
            pass
        return dict(id=self.id, revision=self.revision, deployment=self.deployment,
                    duration=self.duration, state=self.state, error=self.error,
                    result=self.result, log=log,
                    case=self.case, topics=self.topics, capture=self.state == 'finished' and (self.directory / 'capture.pcapng').is_file(),
                    trace=self.state not in ACTIVE and self.trace.is_file())


def verify_sources(sources):
    for path, saved in sources:
        try:
            unchanged = path.is_file() and path.read_bytes() == saved
        except OSError:
            unchanged = False
        if not unchanged:
            raise Conflict(f'Saved source changed outside the editor: {path}')


def signal_group(process, signum):
    try:
        os.killpg(process.pid, signum)
    except ProcessLookupError:
        pass


def execute(command, run, root, env, log):
    if run.stop.is_set():
        return
    process = subprocess.Popen(command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                               stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    while True:
        if run.stop.is_set():
            # The simulation CLI handles TERM and reaps its component sessions.
            signal_group(process, signal.SIGTERM)
            try:
                status = process.wait(timeout=6)
            except subprocess.TimeoutExpired:
                signal_group(process, signal.SIGKILL)
                return process.wait()
            # A build command can leave other processes in its group.
            signal_group(process, signal.SIGKILL)
            return status
        try:
            return process.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            continue


class SimulationRunner:
    def __init__(self, project, sdl_root):
        self.project = project
        self.sdl_root = Path(sdl_root).resolve()
        self.archive = project.state / 'simulations'
        self.lock = threading.Lock()
        self.current = None
        self.worker = None
        self.closed = False

    def snapshot(self):
        with self.lock:
            return self.current.snapshot() if self.current else None

    def check_save(self):
        with self.lock:
            if self.current and self.current.state in ACTIVE:
                raise Conflict('Stop the simulation or wait for it to finish before saving')

    def start(self, revision, deployment, duration, topics=None, case=None):
        if topics is None:
            topics = []
        if not isinstance(topics, list) or len(topics) > 32 or any(
                not isinstance(topic, str) or not re.fullmatch(r'[A-Za-z0-9_.*:?-]{1,256}', topic)
                or topic.startswith('-') for topic in topics):
            raise ValueError('Choose up to 32 topic patterns using names, dots, colons, * or ?')
        horizon = seconds_ns(duration, positive=True)
        if case is not None:
            timeline_case.validate(case, horizon)
        project = self.project
        with project.mutex, self.lock:
            project.check_revision(revision)
            if self.closed or self.current and self.current.state in ACTIVE:
                raise Conflict('A simulation is active or the editor is closing')
            if project.sources_dirty:
                raise Conflict('Save the application sources before starting a simulation')
            if deployment not in project.deployments:
                raise ValueError('Choose a registered deployment')
            deployment_doc = project.document(deployment)
            settings = loads(deployment_doc.text)
            if not isinstance(settings, dict) or settings.get('execution', 'local') != 'local':
                raise ValueError('Choose a local deployment for simulation')
            sources = [(project.resolve(doc.path), doc.baseline) for doc in project.documents.values() if doc.active]
            verify_sources(sources)
            if self.archive.is_symlink():
                raise ValueError('Simulation archive must be inside the editor state directory')
            identifier = secrets.token_hex(12)
            directory = self.archive / identifier
            directory.mkdir(parents=True, mode=0o700)
            run = Run(identifier, directory, project.saved_revision, deployment, duration, topics=tuple(dict.fromkeys(topics)), case=case)
            model_path = project.document(project.root_model).path
            self.current = run
            self.worker = threading.Thread(target=self._run, args=(run, model_path, deployment_doc.path, sources),
                                           name='ose-editor-simulation', daemon=True)
            self.worker.start()
            return run.snapshot()

    def cancel(self, identifier):
        with self.lock:
            run = self.current
            if not run or run.id != identifier:
                raise KeyError(identifier)
            if run.state in ACTIVE:
                run.state = 'stopping'
                run.stop.set()
            return run.snapshot()

    def artifact(self, identifier, filename):
        if not re.fullmatch(r'[a-f0-9]{24}', identifier):
            raise KeyError(identifier)
        with self.lock:
            run = self.current
            if run and run.id == identifier and run.state in ACTIVE:
                raise Conflict('The simulation trace is still being written')
            path = self.archive / identifier / filename
            if path.resolve() != path or not path.is_file():
                raise KeyError(identifier)
            return path

    def trace_path(self, identifier):
        return self.artifact(identifier, 'trace.jsonl')

    def inspect_publication(self, identifier, line_number):
        trace = self.trace_path(identifier)
        capture = self.artifact(identifier, 'capture.pcapng')
        if not 1 <= line_number <= 100_000 or trace.stat().st_size > 16 * 1024 * 1024:
            raise ValueError('Publication outside the timeline limits')
        with trace.open() as stream:
            event = next((json.loads(row) for line, row in enumerate(stream, 1) if line == line_number), None)
        if not event or event.get('event') != 'publication':
            raise ValueError('Select a publication in the trace')
        topic, timestamp = event['topic'], event['time_ns']
        # The capture has no engine handle. Never guess between simultaneous records.
        command = [sys.executable, str(self.sdl_root / 'tools/recording/sdl-recording'), 'inspect',
                   str(capture), '--topic=' + topic, '--from', f'{timestamp}ns', '--duration', '1ns',
                   '--format', 'json', '--limit', '2']
        deps = self.sdl_root / 'build/recording-deps'
        env = dict(os.environ, SDL_ROOT=str(self.sdl_root),
                   PYTHONPATH=os.pathsep.join([str(deps), os.environ.get('PYTHONPATH', '')]))
        try:
            result = subprocess.run(command, cwd=trace.parent, env=env, capture_output=True, timeout=20)
        except subprocess.TimeoutExpired as exc:
            raise ValueError('Capture inspection timed out') from exc
        if result.returncode:
            raise ValueError('Capture inspection failed. Check the SDL recording service.')
        if len(result.stdout) > 1024 * 1024:
            raise ValueError('Decoded preview exceeds 1 MiB. Download the capture for inspection.')
        rows = result.stdout.splitlines()
        if not rows:
            return dict(status='unrecorded')
        if len(rows) > 1:
            return dict(status='ambiguous')
        record = json.loads(rows[0])
        app_id = record.get('metadata', {}).get('ose.app_id')
        if (record['topic'] != topic or record['publish_time_ns'] != timestamp
                or app_id != (str(event['app_id']) if 'app_id' in event else None)):
            return dict(status='unmatched')
        return dict(status='matched', message=record['message'])

    def close(self):
        with self.lock:
            self.closed = True
            if self.current and self.current.state in ACTIVE:
                self.current.stop.set()
            worker = self.worker
        if worker is not None:
            worker.join()

    def _run(self, run, model, deployment, sources):
        error, result = None, None
        root = self.project.root
        env = dict(os.environ, SDL_ROOT=str(self.sdl_root), PYTHONUNBUFFERED='1')
        cli = [sys.executable, '-m', 'ose.cli']
        directory = run.directory
        try:
            with (directory / 'log.txt').open('wb') as log:
                built = execute(cli + ['build', '--model', str(model), '--deployment', str(deployment),
                                       '--build-dir', str(directory), '--sdl-root', str(self.sdl_root)],
                                run, root, env, log)
                if run.stop.is_set():
                    return
                if built != 0:
                    raise ValueError(f'Build failed (exit {built})')
                verify_sources(sources)
                with self.lock:
                    if run.stop.is_set():
                        return
                    run.state = 'running'
                recording = []
                if run.topics:
                    for topic in run.topics:
                        recording.extend(['--record', topic])
                    recording.extend(['--record-file', str(directory / 'capture.pcapng')])
                controls = []
                if run.case:
                    controls = timeline_case.controls(run.case)
                    (directory / 'case.json').write_text(json.dumps(run.case, indent=2) + '\n')
                status = execute(cli + ['run', '--plan', str(directory / 'plan.json'),
                                        '--mode', 'simulated', '--duration', str(run.duration),
                                        '--trace', str(run.trace)] + recording + controls, run, root, env, log)
                summary_path = directory / 'last-status.json'
                if run.stop.is_set() and not summary_path.is_file():
                    return
                if status != 0 and not run.stop.is_set():
                    raise ValueError(f'Simulation failed (exit {status})')
                summary = json.loads(summary_path.read_text())
                result = {key: summary[key] for key in ('stop_reason', 'ticks', 'publications')}
                result['time_ns'] = str(summary['time_ns'])
                if run.case and not run.stop.is_set():
                    checks = timeline_case.evaluate(run.case, run.trace)
                    timeline_case.junit(checks, directory / 'junit.xml')
                    result['checks'] = checks
        except (OSError, ValueError, TypeError, KeyError) as failure:
            error = str(failure)
        finally:
            with self.lock:
                run.result = result
                run.error = error
                run.state = 'stopped' if run.stop.is_set() else 'failed' if error else 'finished'
