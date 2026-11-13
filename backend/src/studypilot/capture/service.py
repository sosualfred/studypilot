"""Captures (API.md 3.4). Every query is scoped to the user; another user's capture is a 404."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import case, func, select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.auth import service as auth_service
from studypilot.capture.ai_schemas import DeadlineExtraction
from studypilot.capture.events import CaptureFailed, CaptureReceived, DeadlineCaptured
from studypilot.capture.inputs import PageText, locate_quote
from studypilot.capture.models import (
    AcademicEvent,
    Capture,
    CaptureKind,
    CaptureStatus,
    EventStatus,
)
from studypilot.capture.normalize import (
    course_key,
    event_times,
    fingerprint,
    local_day,
    names_other_course,
    resolve_timezone,
)
from studypilot.capture.uploads import CheckedFile
from studypilot.core.db import transaction
from studypilot.core.errors import Conflict, NotFound
from studypilot.core.ids import new_id
from studypilot.core.time import utc_now
from studypilot.courses import service as courses
from studypilot.courses.service import CourseBrief
from studypilot.events import Actor, emit, new_event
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


async def capture_material(
    db: AsyncSession, user_id: UUID, material_id: UUID, course_id: UUID, text: str
) -> Capture | None:
    """A text capture of a material's dated passages for its course, once per material (M-21).
    Runs in the caller's transaction. None when the material was captured before."""
    key = f"material:{material_id}"
    if await by_idempotency_key(db, user_id, key):
        return None
    capture = Capture(
        id=new_id(),
        user_id=user_id,
        course_id=course_id,
        material_id=material_id,
        status=CaptureStatus.received,
        idempotency_key=key,
        kind=CaptureKind.text,
        text_content=text,
        mime="text/plain",
        size_bytes=len(text.encode()),
    )
    db.add(capture)
    await db.flush()
    event = CaptureReceived(capture_id=capture.id, kind=capture.kind, course_id=course_id)
    await emit(db, new_event(event, aggregate_id=capture.id, user_id=user_id, actor=Actor.system))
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


def page_key(user_id: UUID, capture_id: UUID, page: int, ext: str) -> str:
    """Rendered PDF pages and their text layers, at fixed keys so a re-render overwrites."""
    return storage.check_key(f"u/{user_id}/capture/{capture_id}/pages/{page}.{ext}")


async def retry_capture(db: AsyncSession, user_id: UUID, capture_id: UUID) -> Capture:
    """Queue a failed capture for extraction again."""
    async with db.begin():
        capture = await get_capture(db, user_id, capture_id)
        if capture.status != CaptureStatus.failed:
            raise Conflict("Only a failed capture can be retried.")
        capture.status, capture.error_code = CaptureStatus.received, None
        event = CaptureReceived(
            capture_id=capture.id, kind=capture.kind, course_id=capture.course_id
        )
        await emit(db, new_event(event, aggregate_id=capture.id, user_id=user_id))
    return capture


def _pick_course(
    capture_course: UUID | None, hint: str | None, courses: list[CourseBrief]
) -> CourseBrief | None:
    """The capture's course, else the one whose code the model read (spaces and case ignored)."""
    if capture_course is not None:
        return next((c for c in courses if c.id == capture_course), None)
    wanted = course_key(hint) if hint else None
    return next((c for c in courses if wanted and course_key(c.code) in wanted), None)


EARLIEST, LATEST = timedelta(days=183), timedelta(days=365)
OTHER_COURSES = "The deadlines here are for other courses. Capture them from those course pages."
# Change detection after a fingerprint match, which already means the same course, type,
# normalized title and day. A field the capture does not state is not a change.
COMPARED = ("start_at", "end_at", "due_at", "location", "weight_pct")
INACTIVE = (EventStatus.cancelled, EventStatus.rejected)


async def _match(db: AsyncSession, event: AcademicEvent, when: datetime) -> None:
    """Fill possible_duplicate_of or supersedes_id (ALGORITHMS.md 8)."""
    same = await db.scalar(
        select(AcademicEvent)
        .where(
            AcademicEvent.user_id == event.user_id,
            AcademicEvent.fingerprint == event.fingerprint,
            AcademicEvent.status.not_in(INACTIVE),
        )
        .order_by((AcademicEvent.status == EventStatus.confirmed).desc(), AcademicEvent.created_at)
        .limit(1)
    )
    if same is not None:
        changed = any(
            getattr(event, f) is not None and getattr(event, f) != getattr(same, f)
            for f in COMPARED
        )
        if same.status == EventStatus.confirmed and changed:
            event.supersedes_id = same.id  # a proposed change to a confirmed event
        else:
            event.possible_duplicate_of = same.id
        return
    similarity = func.similarity(func.lower(AcademicEvent.title), event.title.lower())
    threshold = (
        case((AcademicEvent.course_id.is_(None), 0.75), else_=0.6) if event.course_id else 0.75
    )
    course_ok = (
        (AcademicEvent.course_id == event.course_id) | AcademicEvent.course_id.is_(None)
        if event.course_id
        else true()
    )
    event.possible_duplicate_of = await db.scalar(
        select(AcademicEvent.id)
        .where(
            AcademicEvent.user_id == event.user_id,
            AcademicEvent.status.not_in(INACTIVE),
            AcademicEvent.type == event.type,
            course_ok,
            func.coalesce(AcademicEvent.due_at, AcademicEvent.start_at).between(
                when - timedelta(days=3), when + timedelta(days=3)
            ),
            similarity >= threshold,
        )
        .order_by(similarity.desc())
        .limit(1)
    )


async def save_extraction(
    user_id: UUID,
    capture_id: UUID,
    extraction: DeadlineExtraction,
    pages: dict[int, PageText],
) -> list[UUID]:
    """Turn model output into candidates: UTC times, bboxes, fingerprints and duplicate hints,
    then DeadlineCaptured, in one transaction (AI.md 7.1)."""
    today = utc_now().date()
    async with transaction() as db:
        capture = await db.scalar(
            select(Capture)
            .where(Capture.id == capture_id, Capture.user_id == user_id)
            .with_for_update()
        )
        if capture is None or capture.status != CaptureStatus.extracting:
            return []
        user_tz = await auth_service.user_timezone(db, user_id)
        known = await courses.course_briefs(db, user_id)
        ids: list[UUID] = []
        undated = elsewhere = 0
        codes = [c.code for c in known]
        for found in extraction.candidates:
            course = _pick_course(capture.course_id, found.course_hint, known)
            # Captured from a course page: another course's deadline is left out, not reassigned.
            if (
                capture.course_id
                and course
                and names_other_course(course.code, found.course_hint, codes)
            ):
                elsewhere += 1
                continue
            tz = resolve_timezone(
                found.timezone_text, course_tz=course.timezone if course else None, user_tz=user_tz
            )
            times = event_times(found, tz)
            when = times.due_at or times.start_at
            if when is None:
                # ponytail: academic_events requires a date, so undated finds are dropped; a
                # nullable-date candidate state would let the review screen ask for the date.
                undated += 1
                continue
            notes = [n for n in (found.ambiguity, *times.notes) if n]
            if not today - EARLIEST <= when.date() <= today + LATEST:
                notes.append("The date is far from the current term.")
                for key in ("start", "end", "due"):
                    if key in times.confidence:
                        times.confidence[key] = min(times.confidence[key], 0.5)
            source = found.source.model_copy(update={"capture_id": capture_id})
            if source.quote and source.page in pages:
                box = locate_quote(source.quote, pages[source.page])
                if box is None:  # keep the model's estimate, trust it less
                    times.confidence["source"] = 0.5
                else:
                    source = source.model_copy(update={"bbox": box})
            event = AcademicEvent(
                id=new_id(),
                user_id=user_id,
                course_id=course.id if course else None,
                capture_id=capture_id,
                type=found.type,
                title=found.title,
                start_at=times.start_at,
                end_at=times.end_at,
                due_at=times.due_at,
                all_day=times.all_day,
                timezone=tz,
                location=found.location,
                weight_pct=found.weight_pct,
                status=EventStatus.candidate,
                fingerprint=fingerprint(
                    course.code if course else None, found.type, found.title, local_day(when, tz)
                ),
                source=source,
                field_confidence=times.confidence,
                ambiguity="; ".join(notes)[:300] or None,
            )
            await _match(db, event, when)
            db.add(event)
            ids.append(event.id)
        reason = None
        if not ids and elsewhere:
            reason = OTHER_COURSES
        elif not ids:
            reason = extraction.nothing_found_reason or (
                "No dates could be read." if undated else "No deadlines found."
            )
        capture.status, capture.error_code, capture.nothing_found_reason = (
            CaptureStatus.extracted,
            None,
            reason,
        )
        await db.flush()
        payload = DeadlineCaptured(
            capture_id=capture_id, candidate_ids=ids, nothing_found_reason=reason
        )
        await emit(
            db, new_event(payload, aggregate_id=capture_id, user_id=user_id, actor=Actor.system)
        )
    return ids


async def fail_extraction(user_id: UUID, capture_id: UUID, reason_code: str) -> None:
    async with transaction() as db:
        capture = await db.scalar(
            select(Capture)
            .where(Capture.id == capture_id, Capture.user_id == user_id)
            .with_for_update()
        )
        if capture is None or capture.status != CaptureStatus.extracting:
            return
        capture.status, capture.error_code = CaptureStatus.failed, reason_code
        payload = CaptureFailed(capture_id=capture_id, reason_code=reason_code)
        await emit(
            db, new_event(payload, aggregate_id=capture_id, user_id=user_id, actor=Actor.system)
        )


@dataclass(frozen=True)
class MirrorItem:
    """What the calendar mirror needs from an academic event."""

    id: UUID
    confirmed: bool  # anything else (cancelled, rejected) is removed from the calendar
    version: int
    type: str
    title: str
    course_code: str | None
    start_at: datetime | None
    end_at: datetime | None
    due_at: datetime | None
    all_day: bool
    timezone: str
    location: str | None
    weight_pct: Decimal | None
    calendar_mirror: bool
    gcal_event_id: str | None


async def mirror_item(db: AsyncSession, user_id: UUID, event_id: UUID) -> MirrorItem | None:
    event = await db.scalar(
        select(AcademicEvent).where(AcademicEvent.id == event_id, AcademicEvent.user_id == user_id)
    )
    if event is None:
        return None
    code = None
    if event.course_id is not None:
        code = next(
            (c.code for c in await courses.course_briefs(db, user_id) if c.id == event.course_id),
            None,
        )
    return MirrorItem(
        id=event.id,
        confirmed=event.status == EventStatus.confirmed,
        version=event.version,
        type=event.type,
        title=event.title,
        course_code=code,
        start_at=event.start_at,
        end_at=event.end_at,
        due_at=event.due_at,
        all_day=event.all_day,
        timezone=event.timezone,
        location=event.location,
        weight_pct=event.weight_pct,
        calendar_mirror=event.calendar_mirror,
        gcal_event_id=event.gcal_event_id,
    )


async def set_mirror_state(
    db: AsyncSession,
    user_id: UUID,
    event_id: UUID,
    *,
    gcal_event_id: str | None,
    mirror: bool = True,
) -> None:
    """Mirror bookkeeping for the calendar module: which Google event, and whether to keep
    mirroring (false once the user deleted it in Google Calendar)."""
    event = await db.scalar(
        select(AcademicEvent).where(AcademicEvent.id == event_id, AcademicEvent.user_id == user_id)
    )
    if event is not None:
        event.gcal_event_id, event.calendar_mirror = gcal_event_id, mirror
