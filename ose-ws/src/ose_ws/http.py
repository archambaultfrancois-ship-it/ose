"""Shared HTTP request and response helpers for the web console."""
from fastapi.responses import JSONResponse

from ose_ws.util import APIError, loads, public_numbers, require


async def body(request, limit=2 * 1024**2):
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        require(size <= limit, "Request body exceeds its size limit.", 413, "BODY_TOO_LARGE")
        chunks.append(chunk)
    try:
        value = loads(b"".join(chunks) or b"{}", max_bytes=limit)
    except (ValueError, UnicodeDecodeError):
        raise APIError(400, "INVALID_JSON", "Invalid JSON, duplicate keys, non-finite numbers or excessive structure.") from None
    require(isinstance(value, dict), "The request body must be a JSON object.", 400)
    return value


def idempotency_key(request):
    return request.headers.get("idempotency-key")


def public(value):
    return JSONResponse(public_numbers(value))
