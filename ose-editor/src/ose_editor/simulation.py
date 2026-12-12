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

    def start(self, revision, deployment, duration):
        seconds_ns(duration, positive=True)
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
            run = Run(identifier, directory, project.saved_revision, deployment, duration)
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

    def trace_path(self, identifier):
        if not re.fullmatch(r'[a-f0-9]{24}', identifier):
            raise KeyError(identifier)
        with self.lock:
            run = self.current
            if run and run.id == identifier and run.state in ACTIVE:
                raise Conflict('The simulation trace is still being written')
            path = self.archive / identifier / 'trace.jsonl'
            if path.resolve() != path or not path.is_file():
                raise KeyError(identifier)
            return path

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
                status = execute(cli + ['run', '--plan', str(directory / 'plan.json'),
                                        '--mode', 'simulated', '--duration', str(run.duration),
                                        '--trace', str(run.trace)], run, root, env, log)
                summary_path = directory / 'last-status.json'
                if run.stop.is_set() and not summary_path.is_file():
                    return
                if status != 0 and not run.stop.is_set():
                    raise ValueError(f'Simulation failed (exit {status})')
                summary = json.loads(summary_path.read_text())
                result = {key: summary[key] for key in ('stop_reason', 'ticks', 'publications')}
                result['time_ns'] = str(summary['time_ns'])
        except (OSError, ValueError, TypeError, KeyError) as failure:
            error = str(failure)
        finally:
            with self.lock:
                run.result = result
                run.error = error
                run.state = 'stopped' if run.stop.is_set() else 'failed' if error else 'finished'
