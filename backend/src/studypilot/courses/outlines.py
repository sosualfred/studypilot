"""Course outlines (AI.md 7.2, INTEGRATIONS.md 4): upload, background extraction and the review
payload. Nothing reaches the course until the user confirms it."""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.capture.inputs import extraction_context
from studypilot.capture.normalize import event_times, resolve_timezone
from studypilot.capture.uploads import MB, PDF, pdf_page_count, sniff
from studypilot.core.db import transaction
from studypilot.core.errors import (
    Conflict,
    FieldError,
    NotFound,
    PayloadTooLarge,
    UnsupportedMediaType,
    ValidationFailed,
)
from studypilot.core.ids import new_id
from studypilot.core.time import utc_now
from studypilot.courses import service
from studypilot.courses.ai_schemas import OutlineExtraction
from studypilot.courses.events import (
    CourseUpdated,
    OutlineConfirmed,
    OutlineEvent,
    OutlineExtracted,
    OutlineFailed,
    OutlineSubmitted,
)
from studypilot.courses.models import OutlineRecord
from studypilot.courses.schemas import (
    GradingSchemeIn,
    OutlineConfirmIn,
    OutlineEventOut,
    OutlineOut,
    OutlineReview,
    OutlineStatus,
    TopicIn,
    TopicSource,
)
from studypilot.events import emit, new_event
from studypilot.materials.uploads import check_material
from studypilot.storage import base as storage

OUTLINE_MAX_BYTES = 10 * MB  # API.md 9
OUTLINE_MAX_PAGES = 20
OUTLINE_MAX_CHARS = 60_000  # a Word outline's text, about 15,000 tokens
NOT_AN_OUTLINE = "Upload the outline as a PDF or a Word file (.docx)."


def page_key(user_id: UUID, outline_id: UUID, page: int, ext: str) -> str:
    return storage.check_key(f"u/{user_id}/outline/{outline_id}/pages/{page}.{ext}")


async def submit_outline(
    db: AsyncSession, user_id: UUID, course_id: UUID, data: bytes, filename: str | None
) -> OutlineRecord:
    """Store the PDF or Word file, insert the outline and emit OutlineSubmitted. A Word outline
    counts as one page: the worker sends its text, with no page image."""
    if Path(filename or "").suffix.lower() == ".docx":
        mime, ext, _ = check_material(data, filename)  # a Word package without macros
        pages = 1
    else:
        ext = "pdf"
        try:
            mime = sniff(data, filename)
        except UnsupportedMediaType:
            mime = None
        if mime != PDF:
            raise UnsupportedMediaType(NOT_AN_OUTLINE)
        pages = 0  # counted below, once the size is known to be fine
    if len(data) > OUTLINE_MAX_BYTES:
        raise PayloadTooLarge("Outlines can be up to 10 MB.")
    if mime == PDF:
        pages = pdf_page_count(data)
        if pages > OUTLINE_MAX_PAGES:
            raise PayloadTooLarge(f"Outlines can have up to {OUTLINE_MAX_PAGES} pages.")
    async with db.begin():
        await service.get_course(db, user_id, course_id)  # 404 before anything is stored
    outline_id = new_id()
    key = storage.object_key(user_id, "outline", outline_id, ext)
    # ponytail: as for captures, a failed insert after this leaves an orphan object.
    await storage.get_storage().put(key, data, mime)
    async with db.begin():
        row = OutlineRecord(
            id=outline_id,
            user_id=user_id,
            course_id=course_id,
            storage_key=key,
            page_count=pages,
            status=OutlineStatus.received,
        )
        db.add(row)
        await db.flush()
        event = OutlineSubmitted(extraction_id=outline_id, course_id=course_id)
        await emit(db, new_event(event, aggregate_id=outline_id, user_id=user_id))
    return row


async def get_outline(db: AsyncSession, user_id: UUID, outline_id: UUID) -> OutlineRecord:
    row = await db.scalar(
        select(OutlineRecord).where(
            OutlineRecord.id == outline_id, OutlineRecord.user_id == user_id
        )
    )
    if row is None:
        raise NotFound("Outline not found.")
    return row


def checked(extraction: OutlineExtraction) -> OutlineExtraction:
    """Code's checks on the model's output (AI.md 7.2), added to its warnings."""
    warnings = list(extraction.warnings)
    if not extraction.components:
        warnings.append("No grading scheme found.")
    else:
        total = sum((c.weight_pct for c in extraction.components if not c.is_bonus), Decimal(0))
        if total != 100:
            warnings.append(f"Weights add up to {total.normalize():f}%, not 100%.")
    uncited = [c.name for c in extraction.components if not (c.source.quote or "").strip()]
    if uncited:
        warnings.append(f"No source quote for {', '.join(uncited)}.")
    return extraction.model_copy(update={"warnings": warnings})


def review_events(extraction: OutlineExtraction, tz: str) -> list[OutlineEventOut]:
    """Dated events in UTC, through the same conversion as captures. Undated ones are dropped:
    the prompt leaves them out, and nothing undated can be confirmed."""
    out: list[OutlineEventOut] = []
    for c in extraction.events:
        zone = resolve_timezone(c.timezone_text, course_tz=tz, user_tz=tz)
        times = event_times(c, zone)
        if times.due_at is None and times.start_at is None:
            continue
        out.append(
            OutlineEventOut(
                type=c.type,
                title=c.title,
                start_at=times.start_at,
                end_at=times.end_at,
                due_at=times.due_at,
                all_day=times.all_day,
                timezone=zone,
                location=c.location,
                weight_pct=c.weight_pct,
                ambiguity="; ".join(filter(None, [c.ambiguity, *times.notes])) or None,
                source=c.source,
            )
        )
    return out


async def outline_out(db: AsyncSession, row: OutlineRecord) -> OutlineOut:
    review = None
    if row.result is not None:
        extraction = OutlineExtraction.model_validate(row.result)
        tz = await course_timezone(db, row.user_id, row.course_id)
        review = OutlineReview(
            **extraction.model_dump(exclude={"events"}),
            events=review_events(extraction, tz),
        )
    return OutlineOut(
        id=row.id,
        course_id=row.course_id,
        status=row.status,
        page_count=row.page_count,
        error=row.error,
        created_at=row.created_at,
        review=review,
    )


async def course_timezone(db: AsyncSession, user_id: UUID, course_id: UUID) -> str:
    briefs = {b.id: b for b in await service.course_briefs(db, user_id)}
    brief = briefs.get(course_id)
    return brief.timezone if brief else "America/Toronto"


# The extraction workflow's database work (courses/consumers.py)


@dataclass(frozen=True)
class OutlineJob:
    outline_id: UUID
    user_id: UUID
    course_id: UUID
    storage_key: str
    page_count: int
    context: str  # today, timezone, the course and term dates, for the prompt


async def claim(outline_id: UUID, user_id: UUID) -> OutlineJob | None:
    """Mark a received outline as extracting and gather the prompt context."""
    async with transaction() as db:
        row = await db.scalar(
            select(OutlineRecord)
            .where(OutlineRecord.id == outline_id, OutlineRecord.user_id == user_id)
            .with_for_update()
        )
        if row is None or row.status != OutlineStatus.received:
            return None  # already handled, or gone
        brief = {b.id: b for b in await service.course_briefs(db, user_id)}.get(row.course_id)
        if brief is None:  # archived since the upload
            row.status, row.error = OutlineStatus.failed, "course_archived"
            return None
        row.status = OutlineStatus.extracting
        terms = await service.known_terms(db, user_id)
    context = extraction_context(
        utc_now(),
        brief.timezone,
        [(brief.code, brief.title)],
        [(t.key, t.starts_on, t.ends_on) for t in terms],
    )
    return OutlineJob(outline_id, user_id, row.course_id, row.storage_key, row.page_count, context)


async def save(job: OutlineJob, extraction: OutlineExtraction) -> int:
    """Store the checked result and emit OutlineExtracted; returns the component count."""
    result = checked(extraction)
    async with transaction() as db:
        row = await db.get_one(OutlineRecord, job.outline_id)
        row.status, row.result = OutlineStatus.extracted, result.model_dump(mode="json")
        event = OutlineExtracted(
            extraction_id=job.outline_id,
            course_id=job.course_id,
            components=len(result.components),
            events=len(result.events),
            topics=len(result.topics),
        )
        await emit(db, new_event(event, aggregate_id=job.outline_id, user_id=job.user_id))
    return len(result.components)


async def fail(job: OutlineJob, reason: str) -> None:
    async with transaction() as db:
        row = await db.get_one(OutlineRecord, job.outline_id)
        row.status, row.error = OutlineStatus.failed, reason
        event = OutlineFailed(extraction_id=job.outline_id, course_id=job.course_id, reason=reason)
        await emit(db, new_event(event, aggregate_id=job.outline_id, user_id=job.user_id))


# Confirm (M-02 part 2): everything the review holds, in one transaction


async def _add_topics(
    db: AsyncSession, user_id: UUID, course_id: UUID, topics: list[TopicIn]
) -> list[str]:
    """New topics, with their objectives; names match case-insensitively."""
    # ponytail: a topic that exists keeps its week, description and objectives; editing
    # topics is the topic map's job (CRS-6).
    known = {t.name.lower() for t in await service.topic_briefs(db, user_id, course_id)}
    new: list[TopicIn] = []
    for t in topics:
        if t.name.lower() not in known:
            known.add(t.name.lower())
            new.append(t)
    rows = await service.insert_topics(db, user_id, course_id, new, TopicSource.outline)
    return [r.name for r in rows]


async def confirm_outline(
    db: AsyncSession, user_id: UUID, outline_id: UUID, data: OutlineConfirmIn
) -> OutlineRecord:
    """Write the scheme, topics and course policy fields, and hand the dated events to the
    capture module through OutlineConfirmed. Only an extracted outline can be confirmed."""
    scheme = GradingSchemeIn(components=data.components)
    errors = service.scheme_errors(scheme)
    errors += [
        FieldError(field=f"events.{i}.due_at", message="a due date or a start time is required")
        for i, e in enumerate(data.events)
        if e.due_at is None and e.start_at is None
    ]
    if errors:
        raise ValidationFailed(errors=errors)
    async with db.begin():
        row = await db.scalar(
            select(OutlineRecord)
            .where(OutlineRecord.id == outline_id, OutlineRecord.user_id == user_id)
            .with_for_update()
        )
        if row is None:
            raise NotFound("Outline not found.")
        if row.status != OutlineStatus.extracted:
            raise Conflict(
                "This outline is already confirmed."
                if row.status == OutlineStatus.confirmed
                else "This outline is not ready for review."
            )
        course = await service.get_course(db, user_id, row.course_id)
        await service.replace_scheme(db, user_id, course.id, scheme)
        await _add_topics(db, user_id, course.id, data.topics)
        fields = {
            "ai_policy": data.ai_policy,
            "ai_policy_text": data.ai_policy_text,
            "letter_cutoffs": data.letter_cutoffs,
            "allowed_aids": data.allowed_aids,
        }
        # A field the outline leaves empty (null) keeps the course's value.
        changed = [k for k, v in fields.items() if v is not None and getattr(course, k) != v]
        for k in changed:
            setattr(course, k, fields[k])
        if changed:
            event = CourseUpdated(course_id=course.id, changed_fields=changed)
            await emit(db, new_event(event, aggregate_id=course.id, user_id=user_id))
        row.status = OutlineStatus.confirmed
        confirmed = OutlineConfirmed(
            extraction_id=row.id,
            course_id=course.id,
            events=[OutlineEvent(**e.model_dump(exclude={"course_id"})) for e in data.events],
        )
        await emit(db, new_event(confirmed, aggregate_id=row.id, user_id=user_id))
    return row
