"""Calendar consumers (EVENTS.md 9, INTEGRATIONS.md 2.1)."""

from uuid import UUID

import structlog
from dbos import DBOS

from studypilot.auth import service as auth_service
from studypilot.auth.events import CalendarConnected
from studypilot.calendar import google_client, service
from studypilot.calendar.google_client import CalendarApiError, calendar_path, is_transient
from studypilot.calendar.mirror import deadline_body, google_event_id
from studypilot.calendar.models import CalendarLink, CalendarLinkStatus
from studypilot.capture import service as capture_service
from studypilot.core.config import get_settings
from studypilot.core.db import transaction
from studypilot.core.errors import CalendarNotConnected
from studypilot.events import consumer, load_event

log = structlog.get_logger("studypilot.calendar")
STUDY_CALENDAR = {"summary": "Study (StudyPilot)", "description": "Managed by StudyPilot"}


@DBOS.step(retries_allowed=True, max_attempts=5, should_retry=is_transient)
async def find_study_calendar(user_id: str) -> str | None:
    """The stored Study calendar ID, if Google still has that calendar."""
    async with transaction() as db:
        link = await db.get(CalendarLink, UUID(user_id))
    if link is None or link.study_calendar_id is None:
        return None
    response = await google_client.request(
        UUID(user_id), "GET", calendar_path(link.study_calendar_id)
    )
    return None if response.status_code == 404 else link.study_calendar_id


# ponytail: a crash after Google creates the calendar but before DBOS records this step's
# output creates a second calendar on retry; calendars.insert takes no idempotency key.
@DBOS.step(retries_allowed=True, max_attempts=5, should_retry=is_transient)
async def create_study_calendar(user_id: str) -> str:
    async with transaction() as db:
        timezone = await auth_service.user_timezone(db, UUID(user_id))
    body = {**STUDY_CALENDAR, "timeZone": timezone}
    response = await google_client.request(UUID(user_id), "POST", "/calendars", json=body)
    return response.json()["id"]


@DBOS.step()
async def save_study_calendar(user_id: str, calendar_id: str) -> None:
    async with transaction() as db:
        link = await db.get(CalendarLink, UUID(user_id))
        if link is None:
            db.add(CalendarLink(user_id=UUID(user_id), study_calendar_id=calendar_id))
        else:
            link.study_calendar_id = calendar_id
            link.status = CalendarLinkStatus.active


@consumer(
    "CalendarConnected", name="calendar.ensure_study_calendar", queue="calendar", ordered=True
)
@DBOS.workflow()
async def ensure_study_calendar(event_id: str) -> None:
    """Create the Study calendar unless the stored one still exists."""
    event = await load_event(event_id)
    event.payload_as(CalendarConnected)
    user_id = str(event.user_id)
    try:
        if await find_study_calendar(user_id) is None:
            await save_study_calendar(user_id, await create_study_calendar(user_id))
    except CalendarNotConnected:  # disconnected before this ran; the next connect retries
        log.info("study_calendar_skipped", reason="calendar_not_connected", user_id=user_id)


async def _record(
    user_id: UUID, event_id: UUID, *, gcal_event_id: str | None, mirror: bool = True
) -> None:
    async with transaction() as db:
        await capture_service.set_mirror_state(
            db, user_id, event_id, gcal_event_id=gcal_event_id, mirror=mirror
        )


@DBOS.step(retries_allowed=True, max_attempts=5, should_retry=is_transient)
async def mirror_step(user_id: str, event_id: str) -> str:
    """Bring the Google event in line with the deadline's current state; returns what it did.
    Working from the current state (not the event payload) makes repeats change nothing."""
    uid, eid = UUID(user_id), UUID(event_id)
    async with transaction() as db:
        item = await capture_service.mirror_item(db, uid, eid)
        calendar_id = await service.study_calendar_id(db, uid)
    if item is None:
        return "missing"
    if not item.calendar_mirror:
        return "stopped"  # the user deleted it in Google Calendar; never recreate it
    if calendar_id is None:
        log.warning("deadline_not_mirrored", reason="no_study_calendar", academic_event_id=event_id)
        return "no_calendar"
    events = f"{calendar_path(calendar_id)}/events"
    gid = google_event_id(eid)
    try:
        if not item.confirmed:
            if item.gcal_event_id is not None:
                try:
                    await google_client.request(uid, "DELETE", f"{events}/{gid}")  # 404 is fine
                except CalendarApiError as e:
                    if e.status != 410:  # gone already
                        raise
                await _record(uid, eid, gcal_event_id=None)
            return "deleted"
        body = deadline_body(item, get_settings().base_url)
        if item.gcal_event_id is None:
            try:
                await google_client.request(uid, "POST", events, json=body)
            except CalendarApiError as e:
                if e.status != 409:  # the ID exists, even if cancelled: overwrite and restore it
                    raise
                await google_client.request(
                    uid, "PUT", f"{events}/{gid}", json={**body, "status": "confirmed"}
                )
            await _record(uid, eid, gcal_event_id=gid)
            return "inserted"
        current = await google_client.request(uid, "GET", f"{events}/{gid}")
        if current.status_code == 404 or current.json().get("status") == "cancelled":
            await _record(uid, eid, gcal_event_id=gid, mirror=False)  # CAL-6
            log.info(
                "deadline_mirror_stopped", reason="deleted_in_google", academic_event_id=event_id
            )
            return "user_deleted"
        private = current.json().get("extendedProperties", {}).get("private", {})
        if private.get("sp_version") == str(item.version):
            return "unchanged"
        await google_client.request(uid, "PUT", f"{events}/{gid}", json=body)
        return "updated"
    except CalendarNotConnected:
        log.warning(
            "deadline_not_mirrored", reason="calendar_not_connected", academic_event_id=event_id
        )
        return "not_connected"


@consumer("DeadlineConfirmed", name="calendar.mirror_deadline", queue="calendar", ordered=True)
@consumer("DeadlineChanged", name="calendar.mirror_deadline", queue="calendar", ordered=True)
@consumer("DeadlineCancelled", name="calendar.mirror_deadline", queue="calendar", ordered=True)
@DBOS.workflow()
async def mirror_deadline(event_id: str) -> None:
    """Mirror confirmed, changed and cancelled deadlines (INTEGRATIONS.md 2.3)."""
    event = await load_event(event_id)
    if event.user_id is None:
        return
    outcome = await mirror_step(str(event.user_id), str(event.aggregate_id))
    log.info("deadline_mirror", academic_event_id=str(event.aggregate_id), outcome=outcome)
