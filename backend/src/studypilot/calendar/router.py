"""Calendar status (API.md 3.2). Connect, callback and disconnect live in the auth router."""

from fastapi import APIRouter

from studypilot.auth.deps import DB, CurrentUser
from studypilot.calendar import service
from studypilot.calendar.schemas import CalendarStatus

router = APIRouter(tags=["calendar"])


@router.get("/calendar/status")
async def get_calendar_status(auth: CurrentUser, db: DB) -> CalendarStatus:
    async with db.begin():
        return await service.status(db, auth.user.id)
