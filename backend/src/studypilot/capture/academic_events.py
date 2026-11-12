"""Academic events: confirm, reject and merge candidates, manual entry, edits, cancellation,
listing and the semester overview (API.md 3.4, ALGORITHMS.md 8). Only confirmed events emit
events, so nothing an LLM extracted reaches the calendar or grade math unconfirmed."""

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.auth import service as auth_service
from studypilot.capture import service
from studypilot.capture.events import (
    ChangeSource,
    DeadlineCancelled,
    DeadlineChanged,
    DeadlineConfirmed,
)
from studypilot.capture.models import AcademicEvent, EventStatus, EventType
from studypilot.capture.normalize import fingerprint, local_day
from studypilot.capture.schemas import (
    AcademicEventIn,
    ConfirmOut,
    Decision,
    EventFields,
    Merged,
    OverviewCourse,
    OverviewEvent,
    OverviewWeek,
    SemesterOverview,
)
from studypilot.core.errors import Conflict, FieldError, NotFound, ValidationFailed
from studypilot.core.ids import new_id
from studypilot.core.refs import SourceRef
from studypilot.core.time import utc_now
from studypilot.courses import service as courses
from studypilot.courses.events import OutlineConfirmed
from studypilot.events import EventEnvelope, emit, new_event

log = structlog.get_logger("studypilot.capture")

# What a capture merge may change on an existing event: its stated times, room and weight.
# The title stays the user's; the fingerprint already matched it.
MERGEABLE = ("start_at", "end_at", "due_at", "location", "weight_pct")
REQUIRED = ("type", "title", "all_day", "timezone")
SEASONS = {"winter": (1, 4), "summer": (5, 8), "fall": (9, 12)}  # Concordia's terms, by month
LIST_LIMIT = 500


async def _get(db: AsyncSession, user_id: UUID, event_id: UUID) -> AcademicEvent:
    event = await db.scalar(
        select(AcademicEvent)
        .where(AcademicEvent.id == event_id, AcademicEvent.user_id == user_id)
        .with_for_update()
    )
    if event is None:
        raise NotFound("Event not found.")
    return event


def _apply(event: AcademicEvent, values: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    """Set the fields; returns the changes as {field: (old, new)}."""
    changes: dict[str, tuple[Any, Any]] = {}
    for field, new in values.items():
        old = getattr(event, field)
        if old != new:
            setattr(event, field, new)
            changes[field] = (old, new)
    return changes


async def _check(db: AsyncSession, event: AcademicEvent) -> None:
    """The rules every saved event keeps (422 otherwise); also refreshes the fingerprint."""
    when = event.due_at or event.start_at
    if when is None:
        raise ValidationFailed(
            errors=[FieldError(field="due_at", message="a due date or a start time is required")]
        )
    if event.start_at and event.end_at and event.end_at <= event.start_at:
        raise ValidationFailed(
            errors=[FieldError(field="end_at", message="must be after the start")]
        )
    code = None
    if event.course_id is not None:  # another user's course is a 404
        code = (await courses.get_course(db, event.user_id, event.course_id)).code
    event.fingerprint = fingerprint(code, event.type, event.title, local_day(when, event.timezone))


async def _confirmed(
    db: AsyncSession, event: AcademicEvent, causation: EventEnvelope | None = None
) -> None:
    event.status, event.confirmed_at = EventStatus.confirmed, utc_now()
    payload = DeadlineConfirmed(
        academic_event_id=event.id,
        version=event.version,
        type=event.type,
        title=event.title,
        course_id=event.course_id,
        start_at=event.start_at,
        end_at=event.end_at,
        due_at=event.due_at,
        all_day=event.all_day,
        timezone=event.timezone,
        weight_pct=event.weight_pct,
    )
    await emit(
        db,
        new_event(payload, aggregate_id=event.id, user_id=event.user_id, causation=causation),
    )


async def _changed(
    db: AsyncSession,
    event: AcademicEvent,
    changes: dict[str, tuple[Any, Any]],
    source: ChangeSource,
) -> None:
    event.version += 1
    payload = DeadlineChanged(
        academic_event_id=event.id,
        course_id=event.course_id,
        version=event.version,
        changes=changes,
        source=source,
    )
    await emit(db, new_event(payload, aggregate_id=event.id, user_id=event.user_id))


async def confirm_capture(
    db: AsyncSession, user_id: UUID, capture_id: UUID, decisions: list[Decision]
) -> ConfirmOut:
    """Apply review decisions atomically: any invalid decision rejects them all."""
    out = ConfirmOut(confirmed=[], rejected=[], merged=[])
    if len({d.candidate_id for d in decisions}) < len(decisions):
        raise ValidationFailed(
            errors=[FieldError(field="decisions", message="one decision per candidate")]
        )
    async with db.begin():
        await service.get_capture(db, user_id, capture_id)  # 404 unless theirs
        for decision in decisions:
            candidate = await _get(db, user_id, decision.candidate_id)
            if candidate.capture_id != capture_id:
                raise NotFound("Candidate not found in this capture.")
            if candidate.status != EventStatus.candidate:
                raise Conflict("This candidate was already reviewed.")
            edits = decision.fields.model_dump(exclude_unset=True) if decision.fields else {}
            if decision.action == "reject":
                candidate.status = EventStatus.rejected
                out.rejected.append(candidate.id)
                continue
            target_id = decision.target_event_id or candidate.supersedes_id
            if target_id is None:  # a new event
                _null_required(edits)
                _apply(candidate, edits)
                await _check(db, candidate)
                await _confirmed(db, candidate)
                out.confirmed.append(candidate.id)
                continue
            # An explicit merge, or confirming a proposed change to a confirmed event.
            target = await _get(db, user_id, target_id)
            if target.status != EventStatus.confirmed:
                raise Conflict("Merge only into a confirmed event.")
            stated = {
                f: getattr(candidate, f) for f in MERGEABLE if getattr(candidate, f) is not None
            }
            _null_required(edits)
            changes = _apply(target, stated | edits)
            if changes:
                await _check(db, target)
                await _changed(db, target, changes, "capture")
            candidate.status, candidate.possible_duplicate_of = EventStatus.rejected, target.id
            out.merged.append(Merged(candidate_id=candidate.id, target_event_id=target.id))
    return out


def _null_required(edits: dict[str, Any]) -> None:
    nulls = [f for f in REQUIRED if f in edits and edits[f] is None]
    if nulls:
        raise ValidationFailed(
            errors=[FieldError(field=f, message="cannot be null") for f in nulls]
        )


async def create_event(db: AsyncSession, user_id: UUID, data: AcademicEventIn) -> AcademicEvent:
    """Manual entry, confirmed at once."""
    async with db.begin():
        event = AcademicEvent(
            id=new_id(),
            user_id=user_id,
            status=EventStatus.confirmed,
            version=1,
            source=SourceRef(kind="manual"),
            field_confidence={},
            fingerprint="",
            **data.model_dump(),
        )
        await _check(db, event)
        db.add(event)
        await db.flush()
        await _confirmed(db, event)
    return event


async def update_event(
    db: AsyncSession, user_id: UUID, event_id: UUID, fields: EventFields
) -> AcademicEvent:
    """Edit a candidate, or a confirmed event (DeadlineChanged with the diff)."""
    edits = fields.model_dump(exclude_unset=True)
    _null_required(edits)
    async with db.begin():
        event = await _get(db, user_id, event_id)
        if event.status not in (EventStatus.candidate, EventStatus.confirmed):
            raise Conflict("Rejected and cancelled events cannot be edited.")
        changes = _apply(event, edits)
        if changes:
            await _check(db, event)
            if event.status == EventStatus.confirmed:
                await _changed(db, event, changes, "user")
    return event


async def cancel_event(db: AsyncSession, user_id: UUID, event_id: UUID) -> None:
    """Cancel a confirmed event (DeadlineCancelled) or reject a candidate. Idempotent."""
    async with db.begin():
        event = await _get(db, user_id, event_id)
        if event.status == EventStatus.candidate:
            event.status = EventStatus.rejected
        elif event.status == EventStatus.confirmed:
            event.status = EventStatus.cancelled
            event.version += 1
            payload = DeadlineCancelled(
                academic_event_id=event.id,
                course_id=event.course_id,
                version=event.version,
                source="user",
            )
            await emit(db, new_event(payload, aggregate_id=event.id, user_id=user_id))


async def list_events(
    db: AsyncSession,
    user_id: UUID,
    *,
    start: datetime | None,
    end: datetime | None,
    course_id: UUID | None,
    status: EventStatus,
    event_type: EventType | None,
) -> list[AcademicEvent]:
    when = func.coalesce(AcademicEvent.due_at, AcademicEvent.start_at)
    query = select(AcademicEvent).where(
        AcademicEvent.user_id == user_id, AcademicEvent.status == status
    )
    if start is not None:
        query = query.where(when >= start)
    if end is not None:
        query = query.where(when < end)
    if course_id is not None:
        query = query.where(AcademicEvent.course_id == course_id)
    if event_type is not None:
        query = query.where(AcademicEvent.type == event_type)
    return list(await db.scalars(query.order_by(when).limit(LIST_LIMIT)))


def _term_dates(term: str, known: dict[str, tuple[date, date]]) -> tuple[date, date]:
    if term in known:
        return known[term]
    year, season = term.split("-")
    first, last = SEASONS[season]
    starts = date(int(year), first, 1)
    ends = (date(int(year) + (last == 12), last % 12 + 1, 1)) - timedelta(days=1)
    return starts, ends


async def semester_overview(db: AsyncSession, user_id: UUID, term: str) -> SemesterOverview:
    """Confirmed events of the term grouped by week (Monday start, in the user's zone) and course,
    with stated weights. Term dates come from the institution profile, else the season's months."""
    async with db.begin():
        tz = await auth_service.user_timezone(db, user_id)
        known = {t.key: (t.starts_on, t.ends_on) for t in await courses.known_terms(db, user_id)}
        codes = {c.id: c.code for c in await courses.course_briefs(db, user_id)}
        starts, ends = _term_dates(term, known)
        zone = ZoneInfo(tz)
        events = await list_events(
            db,
            user_id,
            start=datetime.combine(starts, time(), zone).astimezone(UTC),
            end=datetime.combine(ends + timedelta(days=1), time(), zone).astimezone(UTC),
            course_id=None,
            status=EventStatus.confirmed,
            event_type=None,
        )
    first_monday = starts - timedelta(days=starts.weekday())

    def course_groups(items: list[AcademicEvent]) -> list[OverviewCourse]:
        groups: dict[UUID | None, list[AcademicEvent]] = {}
        for e in items:
            groups.setdefault(e.course_id, []).append(e)
        ordered = sorted(
            groups.items(), key=lambda kv: (kv[0] is None, codes.get(kv[0], "") if kv[0] else "")
        )
        return [
            OverviewCourse(
                course_id=course_id,
                code=codes.get(course_id) if course_id else None,
                weight_pct=sum((e.weight_pct or Decimal(0) for e in group), Decimal("0.00")),
                events=[
                    OverviewEvent(
                        id=e.id,
                        type=e.type,
                        title=e.title,
                        when=e.due_at or e.start_at or e.created_at,
                        all_day=e.all_day,
                        weight_pct=e.weight_pct,
                    )
                    for e in group
                ],
            )
            for course_id, group in ordered
        ]

    weeks: dict[int, list[AcademicEvent]] = {}
    for e in events:
        when = e.due_at or e.start_at
        if when is not None:
            weeks.setdefault(
                (when.astimezone(zone).date() - first_monday).days // 7 + 1, []
            ).append(e)
    return SemesterOverview(
        term=term,
        starts_on=starts,
        ends_on=ends,
        timezone=tz,
        weeks=[
            OverviewWeek(
                number=n,
                starts_on=first_monday + timedelta(weeks=n - 1),
                courses=course_groups(items),
            )
            for n, items in sorted(weeks.items())
        ],
        courses=course_groups(events),
    )


async def create_from_outline(
    db: AsyncSession, envelope: EventEnvelope, outline: OutlineConfirmed
) -> int:
    """The dated events of a confirmed outline, confirmed (CAP-7). An event whose fingerprint
    matches a confirmed one is skipped, so a deadline captured earlier is not duplicated."""
    if envelope.user_id is None:
        return 0
    created = 0
    for e in outline.events:
        event = AcademicEvent(
            id=new_id(),
            user_id=envelope.user_id,
            course_id=outline.course_id,
            status=EventStatus.confirmed,
            version=1,
            source=SourceRef(kind="pdf"),
            field_confidence={},
            fingerprint="",
            **e.model_dump(),
        )
        try:
            await _check(db, event)
        except ValidationFailed:  # the review form checks these; never block the others
            log.warning("outline_event_skipped", title=event.title, reason="invalid")
            continue
        same = await db.scalar(
            select(AcademicEvent.id).where(
                AcademicEvent.user_id == event.user_id,
                AcademicEvent.fingerprint == event.fingerprint,
                AcademicEvent.status == EventStatus.confirmed,
            )
        )
        if same is not None:
            continue
        db.add(event)
        await db.flush()
        await _confirmed(db, event, causation=envelope)
        created += 1
    return created
