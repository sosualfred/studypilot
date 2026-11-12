"""Calendar API models (API.md 3.2)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class CalendarStatus(BaseModel):
    status: Literal["not_connected", "active", "needs_reconnect", "revoked"]
    study_calendar_id: str | None = None
    busy_calendar_ids: list[str] = []
    last_synced_at: datetime | None = None
