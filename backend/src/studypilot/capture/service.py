"""Captures (API.md 3.4). Every query is scoped to the user; another user's capture is a 404."""

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.capture.events import CaptureReceived
from studypilot.capture.models import AcademicEvent, Capture, CaptureKind, CaptureStatus
from studypilot.capture.uploads import CheckedFile
from studypilot.core.errors import NotFound
from studypilot.core.ids import new_id
from studypilot.events import emit, new_event
from studypilot.storage import base as storage

IDEMPOTENCY_INDEX = "uq_captures_user_id_idempotency_key"


async def by_idempotency_key(db: AsyncSession, user_id: UUID, key: str) -> Capture | None:
    return await db.scalar(
        select(Capture).where(Capture.user_id == user_id, Capture.idempotency_key == key)
    )


async def create_capture(
    db: AsyncSession,
    user_id: UUID,
    content: CheckedFile | str,
    *,
    course_id: UUID | None,
    idempotency_key: str | None,
) -> Capture:
    """Store the file, insert the capture and emit CaptureReceived. A repeated Idempotency-Key
    returns the first capture."""
    capture_id = new_id()
    capture = Capture(
        id=capture_id,
        user_id=user_id,
        course_id=course_id,
        status=CaptureStatus.received,
        idempotency_key=idempotency_key,
    )
    if isinstance(content, str):
        capture.kind = CaptureKind.text
        capture.text_content = content
        capture.mime = "text/plain"
        capture.size_bytes = len(content.encode())
    else:
        # The object goes first, so the consumer never sees a capture without its file.
        # ponytail: a failed insert after this leaves an orphan object; a sweep can find them.
        key = storage.object_key(user_id, "capture", capture_id, content.ext)
        await storage.get_storage().put(key, content.data, content.mime)
        capture.kind, capture.storage_key, capture.mime = content.kind, key, content.mime
        capture.size_bytes, capture.page_count = len(content.data), content.page_count
    try:
        async with db.begin():
            db.add(capture)
            await db.flush()
            event = CaptureReceived(capture_id=capture_id, kind=capture.kind, course_id=course_id)
            await emit(db, new_event(event, aggregate_id=capture_id, user_id=user_id))
    except IntegrityError as e:
        if idempotency_key is None or IDEMPOTENCY_INDEX not in str(e.orig):
            raise
        async with db.begin():  # the same key raced in from another request
            existing = await by_idempotency_key(db, user_id, idempotency_key)
        if existing is None:
            raise
        return existing
    return capture


async def get_capture(db: AsyncSession, user_id: UUID, capture_id: UUID) -> Capture:
    capture = await db.scalar(
        select(Capture).where(Capture.id == capture_id, Capture.user_id == user_id)
    )
    if capture is None:
        raise NotFound("Capture not found.")
    return capture


async def list_captures(
    db: AsyncSession, user_id: UUID, *, limit: int, before: UUID | None
) -> tuple[list[Capture], UUID | None]:
    """Newest first. UUIDv7 IDs sort by creation time, so the cursor is the last ID seen."""
    query = select(Capture).where(Capture.user_id == user_id)
    if before is not None:
        query = query.where(Capture.id < before)
    rows = list(await db.scalars(query.order_by(Capture.id.desc()).limit(limit + 1)))
    return rows[:limit], rows[limit - 1].id if len(rows) > limit else None


async def candidates(db: AsyncSession, user_id: UUID, capture_id: UUID) -> list[AcademicEvent]:
    query = (
        select(AcademicEvent)
        .where(AcademicEvent.user_id == user_id, AcademicEvent.capture_id == capture_id)
        .order_by(func.coalesce(AcademicEvent.due_at, AcademicEvent.start_at))
    )
    return list(await db.scalars(query))
