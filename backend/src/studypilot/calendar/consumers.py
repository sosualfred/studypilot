"""Calendar consumers (EVENTS.md 9, INTEGRATIONS.md 2.1)."""

from uuid import UUID

import structlog
from dbos import DBOS

from studypilot.auth import service as auth_service
from studypilot.auth.events import CalendarConnected
from studypilot.calendar import google_client
from studypilot.calendar.google_client import calendar_path, is_transient
from studypilot.calendar.models import CalendarLink, CalendarLinkStatus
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
