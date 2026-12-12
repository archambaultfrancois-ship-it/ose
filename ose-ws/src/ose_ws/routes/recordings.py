"""HTTP routes for recordings."""
import asyncio
import os

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, StreamingResponse

from ose_ws.http import body, idempotency_key, public
from ose_ws.schema.adapter import SchemaAdapter
from ose_ws.util import opaque, page, public_numbers, require, utc


def create_router(auth, recordings, operations):
    router = APIRouter(prefix="/api/v1")

    @router.get("/recording-points")
    async def recording_points(request: Request, cursor: str = None, limit: int = 200, search: str = "", kind: str = ""):
        signed_in = auth.get(request)
        await recordings.refresh()
        visible = [dict(point, id=opaque("point", topic)) for topic, point in sorted(recordings.points.items())
                   if signed_in.allows("recordings.create", point["topic"]) and search.lower() in point["topic"].lower() and (not kind or kind == point.get("kind"))]
        # Endpoint details are used by the server, never trusted from a browser.
        for point in visible:
            point.pop("endpoint", None)
        return public(page(visible, cursor, limit))

    @router.post("/recording-points/refresh")
    async def recording_refresh(request: Request):
        signed_in = auth.get(request, mutation=True)
        require(signed_in.allows("admin") or bool(signed_in.permissions.get("recordings.create")), "Permission denied.", 403)
        await recordings.refresh(force=True)
        return {"refreshed_at": utc()}

    @router.get("/recording-points/{identity}/schema")
    async def recording_schema(request: Request, identity: str):
        signed_in = auth.get(request)
        await recordings.refresh()
        require(identity in recordings.point_ids, "Recording point not found.", 404)
        signed_in.check("recordings.create", recordings.points[recordings.point_ids[identity]]["topic"])
        desc = await recordings.describe(identity)
        adapter = await asyncio.to_thread(SchemaAdapter, desc["catalogue"], desc["root"])
        return await asyncio.to_thread(adapter.description)

    @router.post("/recording-filters/validate")
    async def validate_filter(request: Request):
        signed_in, data = auth.get(request, mutation=True), await body(request)
        await recordings.refresh()
        topic = recordings.point_ids.get(data.get("point_id"))
        require(topic is not None, "Recording point not found.", 404)
        signed_in.check("recordings.create", recordings.points[topic]["topic"])
        require(isinstance(data.get("expression"), str) and len(data["expression"]) <= 16384, "Invalid filter expression.")
        desc = await recordings.describe(data["point_id"])
        def validate():
            from ose.recording.filters import prepare_filter
            predicate = prepare_filter(desc, data["expression"])
            predicate.close()
        await asyncio.to_thread(validate)
        return {"valid": True, "location": "source"}

    @router.get("/recordings")
    async def list_recordings(request: Request, cursor: str = None, limit: int = 200):
        signed_in = auth.get(request)
        visible = [recordings.public(capture, signed_in) for capture in recordings.objects.values()
                   if recordings.allowed(signed_in, capture, "recordings.read")]
        identities = page(sorted(c["id"] for c in visible), cursor, limit)
        return public({"items": [c for c in visible if c["id"] in identities["items"]], "next": identities["next"]})

    @router.post("/recordings", status_code=201)
    async def create_recording(request: Request):
        signed_in, data = auth.get(request, mutation=True), await body(request)
        operation = await operations.run(signed_in, "recordings.create", idempotency_key(request), data, lambda: recordings.create(signed_in, data))
        return JSONResponse(public_numbers(operation), status_code=201)

    @router.get("/recordings/{identity}")
    async def get_recording(request: Request, identity: str):
        signed_in = auth.get(request)
        return public(recordings.public(recordings.get(signed_in, identity), signed_in))

    @router.delete("/recordings/{identity}")
    async def delete_recording(request: Request, identity: str):
        signed_in, data = auth.get(request, mutation=True), await body(request)
        require(set(data) == {"delete_files"} and type(data["delete_files"]) is bool,
                "Choose whether to delete capture files with a boolean delete_files field.")
        exists = identity in recordings.objects
        if exists:
            recordings.get(signed_in, identity, "recordings.delete")
        else:
            signed_in.check("recordings.delete", identity)
        return public(await operations.run(signed_in, f"recordings/{identity}/delete", idempotency_key(request), data,
                                           lambda: recordings.delete(signed_in, identity, data["delete_files"]),
                                           replay_only=not exists))

    @router.patch("/recordings/{identity}")
    async def patch_recording(request: Request, identity: str):
        signed_in, data = auth.get(request, mutation=True), await body(request)
        recordings.get(signed_in, identity, "recordings.create")
        return public(await operations.run(signed_in, f"recordings/{identity}/patch", idempotency_key(request), data,
                                           lambda: recordings.patch(signed_in, identity, data)))

    @router.post("/recordings/{identity}/start", status_code=202)
    async def start_recording(request: Request, identity: str):
        signed_in = auth.get(request, mutation=True)
        recordings.get(signed_in, identity, "recordings.create")
        operation = await operations.run(signed_in, f"recordings/{identity}/start", idempotency_key(request), {},
                                         lambda: recordings.start(signed_in, identity), background=True)
        return JSONResponse(operation, status_code=202, headers={"Location": f"/api/v1/operations/{operation['id']}"})

    @router.post("/recordings/{identity}/stop", status_code=202)
    async def stop_recording(request: Request, identity: str):
        signed_in = auth.get(request, mutation=True)
        recordings.get(signed_in, identity, "recordings.stop")
        operation = await operations.run(signed_in, f"recordings/{identity}/stop", idempotency_key(request), {},
                                         lambda: recordings.stop(signed_in, identity), background=True, emergency_stop=True)
        return JSONResponse(operation, status_code=202, headers={"Location": f"/api/v1/operations/{operation['id']}"})

    @router.get("/recordings/{identity}/files")
    async def capture_files(request: Request, identity: str):
        return public({"items": await recordings.files(auth.get(request), identity)})

    @router.get("/files/{identity}/download")
    async def download(request: Request, identity: str):
        fd, name = await recordings.open_file(auth.get(request), identity)
        def stream():
            with os.fdopen(fd, "rb") as source:
                while chunk := source.read(65536):
                    yield chunk
        return StreamingResponse(stream(), media_type="application/octet-stream",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @router.post("/files/{identity}/validate", status_code=202)
    async def validate_file(request: Request, identity: str):
        signed_in = auth.get(request, mutation=True)
        fd, _ = await recordings.open_file(signed_in, identity)
        os.close(fd)
        operation = await operations.run(signed_in, f"files/{identity}/validate", idempotency_key(request), {},
                                         lambda: recordings.validate_file(signed_in, identity), background=True)
        return JSONResponse(operation, status_code=202, headers={"Location": f"/api/v1/operations/{operation['id']}"})

    return router
