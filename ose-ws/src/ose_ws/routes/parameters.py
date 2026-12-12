"""HTTP routes for parameters."""
import asyncio
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response

from ose_ws.http import body, idempotency_key, public
from ose_ws.util import dumps, page, require


def create_router(auth, parameters, operations):
    router = APIRouter(prefix="/api/v1")

    @router.get("/parameters")
    async def parameter_list(request: Request, cursor: str = None, limit: int = 200):
        signed_in = auth.get(request)
        if time.monotonic() - parameters.refreshed > 5:
            await parameters.refresh()
        items = [{"id": identity, "path": path, "permissions": {"read": signed_in.allows("parameters.read", path),
                  "write": signed_in.allows("parameters.write", path)}, "permissions_source": "web_policy"}
                 for identity, path in parameters.inventory.items()
                 if signed_in.allows("parameters.read", path) or signed_in.allows("parameters.write", path)]
        return page(items, cursor, limit)

    async def parameter_path(request, identity, permission, *, mutation=False):
        signed_in = auth.get(request, mutation=mutation)
        path = await parameters.path(identity)
        if permission == "parameters.describe":
            require(signed_in.allows("parameters.read", path) or signed_in.allows("parameters.write", path), "Permission denied.", 403)
        else:
            signed_in.check(permission, path)
        return signed_in, path

    @router.get("/parameters/{identity}/schema")
    async def parameter_schema(request: Request, identity: str):
        _, path = await parameter_path(request, identity, "parameters.describe")
        schema = await parameters.schema(path)
        return await asyncio.to_thread(schema.description)

    @router.get("/parameters/{identity}")
    async def parameter_value(request: Request, identity: str):
        signed_in, path = await parameter_path(request, identity, "parameters.read")
        return await parameters.get(path) | {"block_id": identity, "path": path,
            "permissions": {"read": True, "write": signed_in.allows("parameters.write", path)}, "permissions_source": "web_policy"}

    @router.post("/parameters/{identity}/validate")
    async def parameter_validate(request: Request, identity: str):
        _, path = await parameter_path(request, identity, "parameters.describe", mutation=True)
        return await parameters.validate(path, await body(request))

    @router.put("/parameters/{identity}")
    async def parameter_set(request: Request, identity: str):
        signed_in, path = await parameter_path(request, identity, "parameters.write", mutation=True)
        data = await body(request)
        # Access is checked before looking up an existing idempotency result.
        return public(await operations.run(signed_in, f"parameters/{identity}", idempotency_key(request), data, lambda: parameters.set(path, data)))

    @router.post("/parameter-imports/preview")
    async def import_preview(request: Request):
        signed_in = auth.get(request, mutation=True)
        document = await body(request, 16 * 1024**2)
        return await parameters.preview_import(signed_in, document)

    @router.post("/parameter-imports/{identity}/apply", status_code=202)
    async def apply_import(request: Request, identity: str):
        signed_in = auth.get(request, mutation=True)
        # Resolve idempotency before the volatile import plan: retries after a server
        # restart must return the durable operation rather than dispatch again.
        async def effect():
            plan = parameters.import_plan(signed_in, identity)
            for block in plan["blocks"]:
                signed_in.check("parameters.write", block["path"])
            return await parameters.apply_import(signed_in, plan)
        operation = await operations.run(signed_in, f"parameter-imports/{identity}/apply", idempotency_key(request), {}, effect, background=True)
        return JSONResponse(operation, status_code=202, headers={"Location": f"/api/v1/operations/{operation['id']}"})

    @router.post("/parameter-exports")
    async def export_parameters(request: Request):
        signed_in, data = auth.get(request, mutation=True), await body(request)
        require(isinstance(data.get("block_ids"), list) and len(data["block_ids"]) <= 4096, "Select blocks to export.")
        values = {}
        for identity in data["block_ids"]:
            path = await parameters.path(identity)
            signed_in.check("parameters.read", path)
            value = await parameters.get(path)
            schema = await parameters.schema(path)
            values[path] = schema.convert(value["value"], to_web=False)
        return Response(dumps(values), media_type="application/json", headers={"Content-Disposition": 'attachment; filename="parameters.json"'})

    return router
