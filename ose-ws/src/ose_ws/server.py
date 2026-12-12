"""Authenticated HTTP and WebSocket API with an embedded, offline frontend."""
import asyncio
from contextlib import asynccontextmanager
import logging
from pathlib import Path
import time
from urllib.parse import urlsplit
import uuid

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, FileResponse, Response
from ose.transport.tcp import RemoteError
from ose_ws import __version__
from ose_ws.auth import Auth
from ose_ws.config import loopback
from ose_ws.http import body, idempotency_key, public
from ose_ws.routes.measurements import create_router as measurements_router
from ose_ws.routes.parameters import create_router as parameters_router
from ose_ws.routes.recordings import create_router as recordings_router
from ose_ws.schema.adapter import SchemaAdapter
from ose_ws.schema.compatibility import diagnose
from ose_ws.services.connection import ApplicationConnection
from ose_ws.services.logs import LogReader
from ose_ws.services.flows import FlowManager
from ose.execution.logs import LEVELS
from ose_ws.services.measurements import MeasurementStore
from ose_ws.services.operations import Operations
from ose_ws.services.parameters import ParameterManager
from ose_ws.services.recordings import RecordingManager
from ose_ws.services.status import StatusCollector
from ose_ws.services.simulation import SimulationManager
from ose_ws.storage.state import StateStore
from ose_ws.util import APIError, dumps, loads, opaque, page, public_numbers, require, utc


log = logging.getLogger("ose_ws")


def create_app(config):
    auth = Auth(config)
    connection = ApplicationConnection(config)
    logs = LogReader(connection)
    store = StateStore(config)
    measurements = MeasurementStore(config)
    collector = StatusCollector(config, connection, measurements)
    simulation = SimulationManager(connection, collector)
    flows = FlowManager(config, connection, collector, auth)
    parameters = ParameterManager(config, connection, collector)
    recordings = RecordingManager(config, connection, store)
    operations = Operations(store)

    @asynccontextmanager
    async def lifespan(app):
        try:
            await asyncio.to_thread(auth.load)
            await store.open()
            await recordings.open()
            await collector.start()
            await flows.start()
            await parameters.start()
            app.state.ready = True
            yield
        finally:
            app.state.ready = False
            await operations.close(config["limits"]["shutdown_s"])
            await flows.close()
            await recordings.close()
            await parameters.close()
            await collector.close()
            await logs.close()
            await store.close()

    app = FastAPI(title="OSE Web Console", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.ready = False
    app.state.live_count = 0
    for name, service in (("auth", auth), ("connection", connection), ("store", store),
                          ("measurements", measurements), ("collector", collector), ("parameters", parameters),
                          ("recordings", recordings), ("operations", operations)):
        setattr(app.state, name, service)
    app.state.logs = logs
    app.state.flows = flows

    def session(request, *, mutation=False):
        return auth.get(request, mutation=mutation)

    def error_response(request, error):
        return JSONResponse({"error": {"code": error.code, "message": error.message,
                            "request_id": getattr(request.state, "request_id", None), "details": error.details}}, status_code=error.status)

    @app.exception_handler(APIError)
    async def api_error(request, error):
        return error_response(request, error)

    @app.exception_handler(RemoteError)
    async def remote_error(request, error):
        denied = any(word in str(error).lower() for word in ("denied", "token", "identity", "client session"))
        return error_response(request, APIError(403 if denied else 422, "OSE_REFUSED", str(error)[:500]))

    @app.exception_handler(ValueError)
    @app.exception_handler(KeyError)
    @app.exception_handler(TypeError)
    async def invalid_value(request, error):
        return error_response(request, APIError(422, "INVALID_VALUE", str(error)[:500]))

    @app.exception_handler(OSError)
    @app.exception_handler(ConnectionError)
    @app.exception_handler(asyncio.TimeoutError)
    async def source_error(request, error):
        return error_response(request, APIError(503, "SOURCE_UNAVAILABLE", "The OSE service or local artifact is unavailable."))

    @app.exception_handler(ImportError)
    async def missing_dependency(request, error):
        return error_response(request, APIError(503, "DEPENDENCY_UNAVAILABLE", "Install the compatible SDL Python runtime and optional recording/filter dependencies before using this feature."))

    @app.middleware("http")
    async def headers(request, call_next):
        request.state.request_id = uuid.uuid4().hex
        started = time.monotonic()
        host = urlsplit("//" + request.headers.get("host", "")).hostname or ""
        if config["auth"]["mode"] != "proxy" and not loopback(host):
            response = error_response(request, APIError(403, "HOST_REJECTED", "Local mode requires a loopback Host header."))
        else:
            response = await call_next(request)
        response.headers.update({"X-Request-ID": request.state.request_id, "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY", "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        log.info(dumps({"request_id": request.state.request_id, "method": request.method,
                        "path": request.url.path, "status": response.status_code,
                        "duration_ms": round((time.monotonic() - started) * 1000, 2)}))
        return response

    @app.get("/health/live")
    async def live():
        return {"live": True}

    @app.get("/health/ready")
    async def ready():
        return JSONResponse({"ready": app.state.ready}, status_code=200 if app.state.ready else 503)

    def session_response(signed_in):
        response = public({**signed_in.public(), 'auth_required': config['auth']['mode'] != 'none'})
        response.set_cookie(auth.cookie, signed_in.id, httponly=True, samesite="strict",
                            secure=config["auth"]["mode"] == "proxy", max_age=28800, path="/")
        return response

    @app.post("/api/v1/auth/login")
    async def login(request: Request):
        return session_response(auth.login(request, await body(request, 4096)))

    @app.post("/api/v1/auth/logout")
    async def logout(request: Request):
        signed_in = session(request, mutation=True)
        await flows.release_session(signed_in.id)
        auth.sessions.pop(signed_in.id, None)
        response = Response(status_code=204)
        response.delete_cookie(auth.cookie)
        return response

    @app.get("/api/v1/session")
    async def current_session(request: Request):
        if config['auth']['mode'] == 'none':
            auth.same_origin(request)
            try:
                signed_in = session(request)
            except APIError as error:
                if error.status != 401:
                    raise
                signed_in = auth.login(request, {})
            return session_response(signed_in)
        return {**session(request).public(), 'auth_required': True}

    @app.post("/api/v1/session/renew")
    async def renew_session(request: Request):
        return session(request, mutation=True).public()

    @app.get("/api/v1/openapi.json")
    async def openapi(request: Request):
        session(request).check("admin")
        return app.openapi()

    @app.get("/api/v1/application")
    async def application(request: Request):
        signed_in = session(request)
        value = collector.application() | {"server_version": __version__, "web_protocol": 1,
            "recording_error": recordings.error, "parameter_error": parameters.error,
            "storage_available": not store.failed}
        if not signed_in.allows("admin") and not (signed_in.permissions.get("parameters.read") or signed_in.permissions.get("parameters.write")):
            value.pop("parameter_error")
        return public(value)

    @app.get("/api/v1/components")
    async def components(request: Request):
        session(request).check("components.read")
        return public(collector.diagnostics())

    @app.get('/api/v1/simulation')
    async def simulation_status(request: Request):
        session(request).check('components.read')
        require(collector.snapshot.get('mode') == 'simulated', 'The application is not a simulation.', 409)
        return public(collector.snapshot.get('execution', {}))

    @app.post('/api/v1/simulation/commands')
    async def simulation_command(request: Request):
        signed_in = session(request, mutation=True)
        signed_in.check('simulation.control')
        data = await body(request, 4096)
        require(collector.error is None and collector.snapshot.get('mode') == 'simulated',
                'No simulation is connected.', 409)
        require(data.get('epoch') == collector.snapshot.get('epoch'), 'The simulation changed; refresh its status.', 409)
        return public(await operations.run(signed_in, 'simulation:' + data['epoch'], idempotency_key(request), data,
                                          lambda: simulation.execute(data), background=True))

    @app.get("/api/v1/flow/schema")
    async def flow_schema(request: Request, subscription: str, epoch: str):
        session(request).check("components.read")
        require(collector.error is None, "The OSE application is unavailable.", 503, "SOURCE_UNAVAILABLE")
        require(epoch == collector.snapshot.get("epoch"), "The application changed; refresh its status.", 409, "APPLICATION_CHANGED")
        subscriptions = collector.snapshot.get("observation", {}).get("subscriptions", {})
        require(subscription in subscriptions, "Subscription not found.", 404, "NOT_FOUND")
        client = await connection.connect()
        try:
            desc, catalogue = await client.request("subscription_schema", subscription=subscription, timeout=3)
        finally:
            await client.close()
        require(desc.get("epoch") == epoch == collector.snapshot.get("epoch"),
                "The application changed; refresh its status.", 409, "APPLICATION_CHANGED")
        adapter = await asyncio.to_thread(SchemaAdapter, catalogue.decode(), desc["root"])
        return public(await asyncio.to_thread(adapter.description))

    @app.get("/api/v1/flow/diagnostic")
    async def flow_diagnostic(request: Request, subscription: str, epoch: str):
        session(request).check("components.read")

        def current():
            require(collector.error is None, "The OSE application is unavailable.", 503, "SOURCE_UNAVAILABLE")
            require(epoch == collector.snapshot.get("epoch"),
                    "The application changed; refresh its status.", 409, "APPLICATION_CHANGED")

        current()
        subscriptions = collector.snapshot.get("observation", {}).get("subscriptions", {})
        require(subscription in subscriptions, "Subscription not found.", 404, "NOT_FOUND")
        expected = subscriptions[subscription]
        client = await connection.connect()
        contracts = {}
        try:
            for side in ("source", "destination"):
                desc, catalogue = await client.request("subscription_schema", subscription=subscription, side=side, timeout=3)
                current()
                require(desc.get("epoch") == epoch,
                        "The application changed; refresh its status.", 409, "APPLICATION_CHANGED")
                require(desc.get("side") == side,
                        "Contract diagnostics require an updated OSE runtime; restart OSE with these sources.",
                        503, "CONTRACT_DIAGNOSTIC_UNSUPPORTED")
                require((desc.get("from"), desc.get("to")) == (expected["from"], expected["to"]),
                        "The subscription changed; refresh its status.", 409, "APPLICATION_CHANGED")
                contracts[side] = (catalogue.decode(), desc["root"])
        finally:
            await client.close()
        report = await asyncio.to_thread(diagnose, *contracts["source"], *contracts["destination"])
        current()
        report.update(subscription=subscription, epoch=epoch)
        report["source"]["endpoint"] = expected["from"]
        report["destination"]["endpoint"] = expected["to"]
        return public(report)

    @app.post("/api/v1/flow-watches")
    async def flow_watch(request: Request):
        signed_in = session(request, mutation=True)
        return await flows.watch(signed_in, await body(request, 4096))

    @app.get("/api/v1/flow-watches/{identity}")
    async def flow_snapshot(request: Request, identity: str):
        return public(flows.snapshot(session(request), identity))

    @app.delete("/api/v1/flow-watches/{identity}")
    async def flow_stop(request: Request, identity: str):
        await flows.remove(session(request, mutation=True), identity)
        return Response(status_code=204)

    @app.get('/api/v1/logs')
    async def log_records(request: Request, components: str = '*', levels: str = '', search: str = '',
                          logger: str = '*', after: str = None, epoch: str = None, limit: int = 200):
        signed_in = session(request)
        scopes = ['*'] if signed_in.allows('admin') else signed_in.permissions.get('logs.read', [])
        require(bool(scopes), 'Permission denied.', 403, 'FORBIDDEN')
        selected_levels = levels.split(',') if levels else None
        require(selected_levels is None or all(level in LEVELS.values() for level in selected_levels), 'Invalid log levels.')
        require(1 <= limit <= 200 and len(search) <= 500 and len(logger) <= 200 and len(components) <= 2000,
                'Invalid log filters or page size.')
        require(after is None or after.isascii() and after.isdecimal() and len(after) <= 20, 'Invalid log cursor.')
        result = await logs.query(dict(components=components.split(','), scopes=scopes, levels=selected_levels,
                                       search=search, logger=logger, after=after, epoch=epoch, limit=limit))
        return public(result)

    @app.get("/api/v1/components/{identity}")
    async def component(request: Request, identity: str):
        session(request).check("components.read")
        row = next((r for r in collector.report.get("components", []) if opaque("component", r["name"]) == identity or r["name"] == identity), None)
        require(row is not None, "Component not found.", 404)
        return public(row)

    app.include_router(measurements_router(auth, measurements, collector))

    app.include_router(recordings_router(auth, recordings, operations))

    app.include_router(parameters_router(auth, parameters, operations))

    @app.get("/api/v1/operations")
    async def operation_list(request: Request, cursor: str = None, limit: int = 200):
        signed_in = session(request)
        rows = await store.call(lambda: [store.operation_row(row) for row in store.db.execute("SELECT * FROM operations WHERE status='uncertain' ORDER BY created DESC")])
        return page([row for row in rows if row["actor"] == signed_in.actor or signed_in.allows("admin")], cursor, limit)

    @app.get("/api/v1/operations/{identity}")
    async def operation_value(request: Request, identity: str):
        signed_in = session(request)
        operation = await operations.get(identity)
        require(operation["actor"] == signed_in.actor or signed_in.allows("admin"), "Operation not found.", 404)
        if operation["target"].startswith("parameters/"):
            block_id = operation["target"].split("/")[1]
            path = await parameters.path(block_id)
            signed_in.check("parameters.write", path)
        return public(operation)

    @app.post("/api/v1/operations/{identity}/close-unknown")
    async def close_unknown(request: Request, identity: str):
        signed_in, data = session(request, mutation=True), await body(request)
        signed_in.check("admin")
        require(identity not in operations.tasks, "The operation is still running.", 409)
        require(isinstance(data.get("note"), str) and 1 <= len(data["note"]) <= 1000, "A closure note is required.")
        return await store.close_unknown(identity, signed_in.actor, data["note"])

    @app.get("/api/v1/audit")
    async def audit(request: Request, cursor: str = None, limit: int = 200):
        session(request).check("audit.read")
        return page(await store.audit(), cursor, limit)

    @app.websocket("/api/v1/live")
    async def websocket(socket: WebSocket):
        try:
            signed_in = auth.get(socket)
            auth.same_origin(socket)
            require(bool(socket.headers.get("origin")), "WebSocket Origin is required.", 403)
            require(app.state.live_count < config["auth"]["max_sessions"], "Live connection quota reached.", 429)
        except APIError:
            await socket.close(code=4403)
            return
        app.state.live_count += 1
        try:
            await socket.accept()
        except Exception:
            app.state.live_count -= 1
            return
        subscriptions = {}
        stream_id, sequence = uuid.uuid4().hex, 0
        last_pong, last_ping = time.monotonic(), 0

        async def emit(kind, subscription_id, data):
            nonlocal sequence
            auth.get(socket)
            sequence += 1
            message = dumps(public_numbers({"protocol": 1, "stream_id": stream_id, "sequence": str(sequence),
                "subscription_id": subscription_id, "type": kind, "observed_at": utc(), "data": data}))
            require(len(message.encode()) <= 256 * 1024, "WebSocket message is too large.", 413)
            await asyncio.wait_for(socket.send_text(message), 2)

        def authorize(stream, selection):
            if stream == "flow":
                require(isinstance(selection, list) and len(selection) == 1 and isinstance(selection[0], str), "Select one Live watch.")
                flows.get(signed_in, selection[0])
            elif stream == "components":
                signed_in.check("components.read")
            elif stream == "measurements":
                measurements.authorize_selection(signed_in, selection)
            elif stream == "parameters":
                require(isinstance(selection, list), "Select parameter block identifiers.")
                for identity in selection:
                    require(identity in parameters.inventory, "Parameter block not found.", 404)
                    signed_in.check("parameters.read", parameters.inventory[identity])
            elif stream == "recordings":
                require(signed_in.allows("admin") or bool(signed_in.permissions.get("recordings.read")), "Permission denied.", 403)
            elif stream not in ("application", "operations"):
                raise APIError(400, "INVALID_STREAM", "Unknown stream.")

        try:
            while True:
                now = time.monotonic()
                auth.get(socket)
                if now - last_ping >= 15:
                    await emit("ping", None, {})
                    last_ping = now
                if now - last_pong > 45:
                    break
                try:
                    raw = await asyncio.wait_for(socket.receive_text(), .25)
                    try:
                        data = loads(raw, max_bytes=256 * 1024)
                    except ValueError:
                        raise APIError(400, "INVALID_JSON", "Invalid WebSocket JSON.") from None
                    require(isinstance(data, dict), "A WebSocket command must be an object.", 400)
                    if data.get("action") == "pong":
                        last_pong = now
                    elif data.get("action") == "unsubscribe":
                        subscriptions.pop(data.get("subscription_id"), None)
                    elif data.get("action") == "subscribe":
                        require(len(subscriptions) < 32, "Subscription quota reached.", 429)
                        identity = data.get("subscription_id")
                        require(isinstance(identity, str) and 1 <= len(identity) <= 100, "A subscription_id is required.", 400)
                        stream, selection = data.get("stream"), data.get("selection", [])
                        authorize(stream, selection)
                        cadence = data.get("interval_ms", 1000)
                        require(type(cadence) is int and 250 <= cadence <= 60000, "Invalid stream cadence.")
                        subscriptions[identity] = {"stream": stream, "selection": selection, "interval": cadence / 1000,
                                                   "sent": 0, "cursor": measurements.sequence, "changes": {}}
                        await emit("snapshot_required", identity, {"stream": stream})
                    else:
                        raise APIError(400, "INVALID_ACTION", "Unknown WebSocket action.")
                except asyncio.TimeoutError:
                    pass
                for identity, sub in list(subscriptions.items()):
                    if now - sub["sent"] < sub["interval"]:
                        continue
                    if sub["stream"] == "flow":
                        sub["sent"] = now
                        watch_id = sub["selection"][0]
                        try:
                            snapshot = flows.snapshot(signed_in, watch_id)
                            change = (snapshot["version"], snapshot["status"])
                            if sub["changes"].get(watch_id) != change:
                                sub["changes"][watch_id] = change
                                await emit("flow.sample", identity, snapshot)
                        except APIError as error:
                            await emit("flow.sample", identity, {"watch_id": watch_id, "status": "unavailable", "error": error.message, "sample": None})
                            subscriptions.pop(identity, None)
                        continue
                    authorize(sub["stream"], sub["selection"])
                    sub["sent"] = now
                    stream = sub["stream"]
                    if stream == "measurements":
                        segments, total = [], 0
                        evicted = bool(measurements.order and measurements.order[0][1][0] > sub["cursor"] + 1)
                        for segment in measurements.segments.values():
                            if segment["measurement_id"] not in sub["selection"]:
                                continue
                            points = [p for p in segment["points"] if p[0] > sub["cursor"]]
                            total += len(points)
                            for offset in range(0, min(len(points), 4096), 128):
                                if total > 4096:
                                    break
                                segments.append({"segment_id": segment["id"], "measurement_id": segment["measurement_id"],
                                    "points": [{"sequence": str(p[0]), "time": p[1] * 1000, "value": p[3], "quality": p[4]} for p in points[offset:offset + 128]]})
                        if total > 4096 or evicted:
                            await emit("resync_required", identity, {"reason": "Point buffer exceeded; reload HTTP history."})
                        else:
                            for segment in segments:
                                await emit("measurements.points", identity, segment)
                        sub["cursor"] = measurements.sequence
                    elif stream == "parameters":
                        for block in sub["selection"]:
                            changed = parameters.changes.get(block, 0)
                            if sub["changes"].get(block) != changed:
                                sub["changes"][block] = changed
                                await emit("parameters.changed", identity, {"block_id": block})
                    elif stream == 'application':
                        await emit('application.changed', identity, collector.application())
                    else:
                        await emit(stream + ".changed", identity, {"refresh": True})
        except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
            pass
        except APIError as error:
            try:
                await socket.send_text(dumps({"type": "error", "error": {"code": error.code, "message": error.message}}))
                await socket.close(code=4401 if error.status == 401 else 4403)
            except (RuntimeError, WebSocketDisconnect):
                pass
        finally:
            app.state.live_count -= 1
            for sub in subscriptions.values():
                if sub["stream"] == "flow":
                    try:
                        await flows.remove(signed_in, sub["selection"][0])
                    except APIError:
                        pass
            try:
                await socket.close(code=1000)
            except (RuntimeError, WebSocketDisconnect):
                pass

    static = Path(__file__).parent / "static"

    @app.get("/")
    async def frontend():
        if not (static / "index.html").is_file():
            return JSONResponse({"error": {"code": "FRONTEND_NOT_BUILT", "message": "Build the frontend before packaging ose-ws."}}, status_code=503)
        return FileResponse(static / "index.html")

    @app.get("/assets/{name}")
    async def asset(name: str):
        require("/" not in name and "\\" not in name and name not in (".", ".."), "Asset not found.", 404)
        path = static / "assets" / name
        require(path.is_file() and not path.is_symlink(), "Asset not found.", 404)
        return FileResponse(path)

    return app
