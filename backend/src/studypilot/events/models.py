"""The events table: transactional outbox and append-only log (DATA_MODEL.md 11)."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Identity, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from studypilot.core.db import Base, StrEnumType, enum_check


class Actor(StrEnum):
    user = "user"
    system = "system"
    extension = "extension"
    ics = "ics"
    calendar = "calendar"


class EventRow(Base):
    __tablename__ = "events"
    __table_args__ = (
        enum_check("actor", Actor),
        Index(
            "ix_events_undispatched", "global_seq", postgresql_where=text("dispatched_at IS NULL")
        ),
        Index(None, "user_id", "global_seq"),
        Index(None, "aggregate_type", "aggregate_id", "global_seq"),
        Index(None, "type", "global_seq"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    # Assigned at insert, not commit: order by it, but never use it as a dispatch high-water mark.
    global_seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True), unique=True)
    type: Mapped[str]
    schema_version: Mapped[int]
    # NULL only for system events. Cascade so account deletion also removes the user's log.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    aggregate_type: Mapped[str]
    aggregate_id: Mapped[uuid.UUID]
    occurred_at: Mapped[datetime]
    causation_id: Mapped[uuid.UUID | None]
    correlation_id: Mapped[uuid.UUID]
    actor: Mapped[Actor] = mapped_column(StrEnumType(Actor))
    payload: Mapped[dict[str, Any]]  # validated by the event registry
    dispatched_at: Mapped[datetime | None]
