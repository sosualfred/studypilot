"""Request bodies read under a byte cap (AUTH_SECURITY.md 12): an oversize upload, chunked or
not, stops being read as soon as it passes the limit."""

from starlette.requests import Request
from starlette.types import Message

from studypilot.core.errors import PayloadTooLarge


def capped_request(request: Request, limit: int, message: str) -> Request:
    """The same request, with a body that raises 413 past `limit` bytes."""
    if int(request.headers.get("content-length") or 0) > limit:
        raise PayloadTooLarge(message)
    receive, seen = request.receive, 0

    async def wrapped() -> Message:
        nonlocal seen
        msg = await receive()
        if msg["type"] == "http.request":
            seen += len(msg.get("body", b""))
            if seen > limit:
                raise PayloadTooLarge(message)
        return msg

    return Request(request.scope, wrapped)
