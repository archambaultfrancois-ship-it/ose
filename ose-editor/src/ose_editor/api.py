"""Local project HTTP API with revision checks and browser-origin protection."""
from contextlib import asynccontextmanager
import hmac
import ipaddress
import json
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .project import Conflict
from .simulation import SimulationRunner
from .validation import Validator


def create_app(project, sdl_root, token=None):
    project.sdl_root = Path(sdl_root).resolve()
    validator = Validator(project, sdl_root)
    simulation = SimulationRunner(project, sdl_root)

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            simulation.close()
            validator.close()
            project.close()

    app = FastAPI(title='OSE Model Editor', version=__version__, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.token = token
    app.state.project = project
    app.state.validator = validator

    @app.middleware('http')
    async def protect(request: Request, call_next):
        if request.url.path.startswith('/api/'):
            host = request.headers.get('host', '')
            if token is None:
                hostname = urlsplit('//' + host).hostname or ''
                try:
                    local = ipaddress.ip_address(hostname).is_loopback
                except ValueError:
                    local = hostname == 'localhost'
                if not local:
                    return JSONResponse({'message': 'Local mode requires a loopback Host header'}, status_code=403)
            origin = request.headers.get('origin')
            if origin and origin not in (f'http://{host}', f'https://{host}'):
                return JSONResponse({'message': 'Cross-origin access is not allowed'}, status_code=403)
            supplied = request.headers.get('authorization', '').removeprefix('Bearer ')
            if request.url.path != '/api/v1/auth' and token is not None and not hmac.compare_digest(supplied, token):
                return JSONResponse({'message': 'Enter the editor access token'}, status_code=401)
            length = request.headers.get('content-length')
            if length and int(length) > 8 * 1024 * 1024:
                return JSONResponse({'message': 'Request exceeds the 8 MiB limit'}, status_code=413)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'self'"
        return response

    @app.exception_handler(Conflict)
    async def conflict(request, error):
        return JSONResponse({'message': str(error), 'conflicts': getattr(error, 'conflicts', [])}, status_code=409)

    @app.exception_handler(ValueError)
    async def invalid(request, error):
        return JSONResponse({'message': str(error)}, status_code=422)

    @app.exception_handler(KeyError)
    async def missing(request, error):
        return JSONResponse({'message': 'Object no longer exists: ' + str(error)}, status_code=404)

    @app.get('/api/v1/project')
    def read_project():
        with project.mutex:
            return project.projection()

    @app.get('/api/v1/auth')
    def authentication():
        return {'auth_required': token is not None}

    @app.get('/api/v1/capabilities')
    def capabilities():
        import importlib.metadata
        try:
            engine = importlib.metadata.version('ose')
        except importlib.metadata.PackageNotFoundError:
            engine = 'checkout-v1'
        coverage = Path(__file__).with_name('coverage.json')
        return {'editor': __version__, 'ose': engine, 'model_version': 2, 'model_versions': [2], 'sdl': 'SDL2/source-v1', 'sdl_root': str(validator.sdl_root),
                'coverage': json.loads(coverage.read_text()) if coverage.exists() else [],
                'formats': ['json', 'sdl', 'yaml', 'xsd'], 'validation': True, 'subsystems': True,
                'business_code_execution': True}

    @app.get('/api/v1/document')
    def document(file: str):
        with project.mutex:
            doc = project.document(file)
            return {'file': file, 'text': doc.text, 'revision': project.revision, 'format': doc.format}

    @app.get('/api/v1/changes')
    def changes():
        with project.mutex:
            return {'revision': project.revision, 'changes': project.differences()}

    @app.get('/api/v1/graph-baseline')
    def saved_graph(model: str, revision: str, deployment: str | None = None):
        from .subsystems import graph_baseline
        with project.mutex:
            project.check_revision(revision)
            return graph_baseline(project, model, deployment)

    @app.post('/api/v1/commands/prepare')
    def prepare(body: dict):
        return project.prepare(body['command'], body['revision'])

    @app.post('/api/v1/commands/apply')
    def apply(body: dict):
        return project.apply(body['id'], body['revision'])

    @app.post('/api/v1/undo')
    def undo(body: dict):
        return project.undo(body['revision'])

    @app.post('/api/v1/redo')
    def redo(body: dict):
        return project.undo(body['revision'], redo=True)

    @app.post('/api/v1/save')
    def save(body: dict):
        with project.mutex:
            simulation.check_save()
            return project.save(body['revision'], body.get('allow_invalid', False))

    @app.get('/api/v1/simulation')
    def simulation_status():
        return simulation.snapshot()

    @app.post('/api/v1/simulation', status_code=202)
    def start_simulation(body: dict):
        return simulation.start(body['revision'], body.get('deployment'), body.get('duration'), body.get('topics'), body.get('case'))

    @app.delete('/api/v1/simulation/{identifier}')
    def stop_simulation(identifier: str):
        return simulation.cancel(identifier)

    @app.get('/api/v1/simulation/runner')
    def download_runner():
        return FileResponse(Path(__file__).with_name('timeline_case.py'), media_type='text/plain',
                            filename='timeline_case.py')

    @app.get('/api/v1/simulation/{identifier}/junit')
    def download_junit(identifier: str):
        return FileResponse(simulation.artifact(identifier, 'junit.xml'), media_type='application/xml',
                            filename='simulation-results.xml')

    @app.get('/api/v1/simulation/{identifier}/trace')
    def download_trace(identifier: str):
        return FileResponse(simulation.trace_path(identifier), media_type='application/x-ndjson',
                            filename=f'simulation-{identifier}.jsonl')

    @app.get('/api/v1/simulation/{identifier}/capture')
    def download_capture(identifier: str):
        return FileResponse(simulation.artifact(identifier, 'capture.pcapng'), media_type='application/octet-stream',
                            filename=f'simulation-{identifier}.pcapng')

    @app.get('/api/v1/simulation/{identifier}/publication/{line}')
    def inspect_publication(identifier: str, line: int):
        return simulation.inspect_publication(identifier, line)

    @app.post('/api/v1/recovery')
    def recover(body: dict):
        return project.recover(body['choice'])

    @app.post('/api/v1/draft-recovery')
    def recover_draft(body: dict):
        return project.recover_draft(body['revision'], body.get('restore', False))

    @app.post('/api/v1/validation')
    def start_validation(body: dict):
        return validator.start(body['revision'], body.get('deployment'), body.get('schema'))

    @app.get('/api/v1/validation/{identifier}')
    def validation(identifier: str):
        result = validator.snapshot(identifier)
        result['stale'] = result['revision'] != project.revision
        return result

    @app.delete('/api/v1/validation/{identifier}')
    def cancel_validation(identifier: str):
        return validator.cancel(identifier)

    @app.get('/api/v1/usages')
    def usages(name: str):
        result = []
        with project.mutex:
            for key, doc in project.documents.items():
                if not doc.active:
                    continue
                # Source occurrences are explicitly labelled; parsed rename
                # commands use semantic references rather than this search.
                for number, line in enumerate(doc.text.splitlines(), 1):
                    if name in line:
                        result.append({'file': key, 'line': number, 'text': line.strip()[:240], 'kind': 'source occurrence'})
        return {'items': result[:1000], 'external_consumers': 'Not assessed'}

    static = Path(__file__).with_name('static')
    if static.is_dir():
        app.mount('/', StaticFiles(directory=static, html=True), name='frontend')
    return app
