"""Captures (API.md 3.4). The upload body is parsed here, under a byte cap, so an oversize
request stops being read as soon as it passes the limit."""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Path, Query, Request
from fastapi.responses import StreamingResponse
from starlette.datastructures import UploadFile
from starlette.types import Message, Receive

from studypilot.auth.deps import DB, CurrentUser
from studypilot.capture import service
from studypilot.capture.schemas import CandidateOut, CaptureDetail, CaptureOut, CapturePage
from studypilot.capture.uploads import REQUEST_MAX_BYTES, TEXT_MAX_CHARS, check_file
from studypilot.core.errors import FieldError, NotFound, PayloadTooLarge, ValidationFailed
from studypilot.courses import service as courses
from studypilot.storage import base as storage

router = APIRouter(tags=["captures"])
FILE_HEADERS = {  # AUTH_SECURITY.md 11
    "Content-Disposition": "inline",
    "Content-Security-Policy": "sandbox",
    "Cache-Control": "private, max-age=300",
}
UPLOAD_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "properties": {
                        "file": {"type": "string", "format": "binary"},
                        "text": {"type": "string", "maxLength": TEXT_MAX_CHARS},
                        "course_id": {"type": "string", "format": "uuid"},
                    },
                }
            }
        },
    }
}


def _capped(receive: Receive, limit: int) -> Receive:
    seen = 0

    async def wrapped() -> Message:
        nonlocal seen
        message = await receive()
        if message["type"] == "http.request":
            seen += len(message.get("body", b""))
            if seen > limit:
                raise PayloadTooLarge("Uploads can be up to 25 MB.")
        return message

    return wrapped


def _invalid(field: str, message: str) -> ValidationFailed:
    return ValidationFailed(errors=[FieldError(field=field, message=message)])


@router.post("/captures", status_code=202, openapi_extra=UPLOAD_BODY)
async def create_capture(
    request: Request,
    auth: CurrentUser,
    db: DB,
    idempotency_key: Annotated[str | None, Header(max_length=200)] = None,
) -> CaptureOut:
    """A file (JPEG, PNG, WebP, HEIC or PDF) or text, plus an optional course."""
    if idempotency_key:
        async with db.begin():
            existing = await service.by_idempotency_key(db, auth.user.id, idempotency_key)
        if existing is not None:
            return CaptureOut.model_validate(existing)
    if int(request.headers.get("content-length") or 0) > REQUEST_MAX_BYTES:
        raise PayloadTooLarge("Uploads can be up to 25 MB.")
    capped = Request(request.scope, _capped(request.receive, REQUEST_MAX_BYTES))
    async with capped.form(max_files=1, max_fields=2) as form:
        file, text, course = form.get("file"), form.get("text"), form.get("course_id")
        if isinstance(file, UploadFile) == isinstance(text, str):
            raise _invalid("file", "send a file or text, not both")
        content: str | None = None
        if isinstance(text, str):
            content = text.strip()
            if not content:
                raise _invalid("text", "is empty")
            if len(content) > TEXT_MAX_CHARS:
                raise _invalid("text", f"can be up to {TEXT_MAX_CHARS:,} characters")
        data = await file.read() if isinstance(file, UploadFile) else b""
        filename = file.filename if isinstance(file, UploadFile) else None
    course_id: UUID | None = None
    if isinstance(course, str) and course:
        try:
            course_id = UUID(course)
        except ValueError:
            raise _invalid("course_id", "is not a UUID") from None
        async with db.begin():
            await courses.get_course(db, auth.user.id, course_id)  # 404 unless it is theirs
    checked = (
        content if content is not None else await asyncio.to_thread(check_file, data, filename)
    )
    capture = await service.create_capture(
        db, auth.user.id, checked, course_id=course_id, idempotency_key=idempotency_key or None
    )
    return CaptureOut.model_validate(capture)


@router.get("/captures")
async def list_captures(
    auth: CurrentUser,
    db: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: UUID | None = None,
) -> CapturePage:
    async with db.begin():
        items, next_id = await service.list_captures(db, auth.user.id, limit=limit, before=cursor)
    return CapturePage(
        items=[CaptureOut.model_validate(c) for c in items],
        next_cursor=str(next_id) if next_id else None,
    )


@router.get("/captures/{capture_id}")
async def get_capture(auth: CurrentUser, capture_id: UUID, db: DB) -> CaptureDetail:
    async with db.begin():
        capture = await service.get_capture(db, auth.user.id, capture_id)
        found = await service.candidates(db, auth.user.id, capture_id)
    return CaptureDetail.model_validate(
        {
            **CaptureOut.model_validate(capture).model_dump(),
            "candidates": [CandidateOut.model_validate(c) for c in found],
        }
    )


async def _stream(key: str, mime: str | None) -> StreamingResponse:
    """A stored object, inline and sandboxed. The first chunk is read now, so a missing object is
    a 404 rather than a broken stream."""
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

    return StreamingResponse(body(), media_type=mime, headers=FILE_HEADERS)


@router.get("/captures/{capture_id}/file", response_class=StreamingResponse)
async def get_capture_file(auth: CurrentUser, capture_id: UUID, db: DB) -> StreamingResponse:
    """The stored file: the re-encoded image or the PDF."""
    async with db.begin():
        capture = await service.get_capture(db, auth.user.id, capture_id)
    if capture.storage_key is None:
        raise NotFound("This capture has no file.")
    return await _stream(capture.storage_key, capture.mime)


@router.get("/captures/{capture_id}/pages/{page}", response_class=StreamingResponse)
async def get_capture_page(
    auth: CurrentUser, capture_id: UUID, page: Annotated[int, Path(ge=1)], db: DB
) -> StreamingResponse:
    """A PDF page as rendered for extraction (PNG)."""
    async with db.begin():
        capture = await service.get_capture(db, auth.user.id, capture_id)
    if capture.page_count is None or page > capture.page_count:
        raise NotFound("No such page.")
    return await _stream(service.page_key(auth.user.id, capture_id, page, "png"), "image/png")


@router.post("/captures/{capture_id}/retry", status_code=202)
async def retry_capture(auth: CurrentUser, capture_id: UUID, db: DB) -> CaptureOut:
    """Extract a failed capture again. 409 unless it failed."""
    return CaptureOut.model_validate(await service.retry_capture(db, auth.user.id, capture_id))
