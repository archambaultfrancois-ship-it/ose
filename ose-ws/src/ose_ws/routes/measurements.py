"""HTTP routes for measurements."""
import asyncio
import csv
import io

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

from ose_ws.http import body, public
from ose_ws.util import page, require, timestamp


def create_router(auth, measurements, collector):
    router = APIRouter(prefix="/api/v1")

    @router.get("/measurements")
    async def measurement_catalogue(request: Request, cursor: str = None, limit: int = 200, search: str = ""):
        signed_in = auth.get(request)
        items = [item for item in measurements.catalogue.values()
                 if signed_in.allows("measurements.read", item["name"]) and search.lower() in item["name"].lower()]
        # Cursor identity is based on inventory, not constantly changing current values.
        identities = page(sorted(item["id"] for item in items), cursor, limit)
        return public({"items": [measurements.catalogue[identity] for identity in identities["items"]], "next": identities["next"],
                       "observed_at": collector.last_success, "error": collector.error})

    @router.post("/measurement-watches")
    async def watch(request: Request):
        signed_in, data = auth.get(request, mutation=True), await body(request)
        ids = measurements.authorize_selection(signed_in, data.get("measurement_ids"))
        return measurements.watch(signed_in.actor, ids, data.get("id"))

    @router.delete("/measurement-watches/{identity}")
    async def unwatch(request: Request, identity: str):
        measurements.unwatch(auth.get(request, mutation=True).actor, identity)
        return Response(status_code=204)

    @router.get("/series")
    async def series(request: Request, ids: str, start: float = None, end: float = None, max_points: int = 5000, cursor: str = None):
        selected = measurements.authorize_selection(auth.get(request), ids.split(","))
        require(start is None or end is None or start <= end, "Invalid time window.")
        require(8 <= max_points <= 5000 and len(selected) <= 128, "Invalid history point or series budget.")
        matching, next_cursor = measurements.snapshot(selected, cursor)
        basis = "simulated" if collector.snapshot.get("mode") == "simulated" else "realtime"
        matching = [segment for segment in matching if segment.get("time_basis", "realtime") == basis]
        result = await asyncio.to_thread(measurements.render, matching, start, end, max_points, next_cursor)
        return await asyncio.to_thread(public, result)

    @router.get("/series/export")
    async def series_export(request: Request, ids: str):
        selected = set(measurements.authorize_selection(auth.get(request), ids.split(",")))
        measurements.evict()
        # A bounded snapshot protects this download from concurrent buffer eviction.
        snapshot = [(segment["id"], segment["name"], segment.get("time_basis", "realtime"), list(segment["points"])) for segment in measurements.segments.values()
                    if segment["measurement_id"] in selected]
        def stream():
            output = io.StringIO()
            writer = csv.writer(output)
            writer.writerow(["observed_at", "sequence", "segment", "measurement", "value", "quality", "time_basis", "simulated_seconds"])
            yield output.getvalue()
            for segment_id, name, basis, points in snapshot:
                for point in points:
                    output.seek(0)
                    output.truncate(0)
                    writer.writerow([timestamp(point[1]) if basis == "realtime" else "", point[0], segment_id, name, point[3], point[4], basis, point[1] if basis == "simulated" else ""])
                    yield output.getvalue()
        return StreamingResponse(stream(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="observations.csv"'})

    return router
