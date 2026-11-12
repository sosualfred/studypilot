"""Calendar public functions for other modules."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.auth import service as auth_service
from studypilot.calendar.models import CalendarLink
from studypilot.calendar.schemas import CalendarStatus


async def status(db: AsyncSession, user_id: UUID) -> CalendarStatus:
    credential = await auth_service.calendar_status(db, user_id)
    if credential is None:
        return CalendarStatus(status="not_connected")
    link = await db.get(CalendarLink, user_id)
    return CalendarStatus.model_validate(
        {
            "status": credential,
            "study_calendar_id": link.study_calendar_id if link else None,
            "busy_calendar_ids": link.busy_calendar_ids if link else [],
            "last_synced_at": link.last_synced_at if link else None,
        }
    )


async def study_calendar_id(db: AsyncSession, user_id: UUID) -> str | None:
    link = await db.get(CalendarLink, user_id)
    return link.study_calendar_id if link else None
