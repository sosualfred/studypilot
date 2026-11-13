"""Stored user files as HTTP responses: same origin, inline and sandboxed (AUTH_SECURITY.md 11)."""

from collections.abc import AsyncIterator

from fastapi.responses import StreamingResponse

from studypilot.core.errors import NotFound
from studypilot.storage import base as storage

FILE_HEADERS = {
    "Content-Disposition": "inline",
    "Content-Security-Policy": "sandbox",
    "Cache-Control": "private, max-age=300",
}
# A saved web page also loads nothing from its site (images, fonts, trackers).
PAGE_CSP = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"


async def stream_object(key: str, mime: str | None) -> StreamingResponse:
    """The first chunk is read now, so a missing object is a 404 rather than a broken stream.
    Text types are served as UTF-8."""
    chunks = storage.get_storage().get_stream(key)
    try:
        first = await anext(chunks)
    except storage.ObjectNotFound:
        raise NotFound("The file is missing.") from None
    except StopAsyncIteration:
        first = b""

    async def body() -> AsyncIterator[bytes]:
        yield first
        async for chunk in chunks:
            yield chunk

    headers = FILE_HEADERS
    if mime == "text/html":
        headers = {**FILE_HEADERS, "Content-Security-Policy": PAGE_CSP}
    return StreamingResponse(body(), media_type=mime, headers=headers)
