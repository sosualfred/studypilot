"""Calendar link table (DATA_MODEL.md 8)."""

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import ForeignKey, text
from sqlalchemy.orm import Mapped, mapped_column

from studypilot.core.db import Base, StrEnumType, UpdatedAt, enum_check


class CalendarLinkStatus(StrEnum):
    active = "active"
    needs_reconnect = "needs_reconnect"
    disconnected = "disconnected"


class CalendarLink(Base):
    __tablename__ = "calendar_links"
    __table_args__ = (enum_check("status", CalendarLinkStatus),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    study_calendar_id: Mapped[str | None]
    busy_calendar_ids: Mapped[list[str]] = mapped_column(server_default=text("'{primary}'"))
    last_synced_at: Mapped[datetime | None]
    status: Mapped[CalendarLinkStatus] = mapped_column(
        StrEnumType(CalendarLinkStatus), server_default="active"
    )
    updated_at: Mapped[UpdatedAt]
