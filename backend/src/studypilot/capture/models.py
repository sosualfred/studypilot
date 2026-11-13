"""Capture tables, Phase 0 subset (DATA_MODEL.md 4)."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, false, text, true
from sqlalchemy.orm import Mapped, mapped_column

from studypilot.core.db import (
    PK,
    Base,
    CreatedAt,
    PydanticJSON,
    StrEnumType,
    UpdatedAt,
    UserId,
    enum_check,
)
from studypilot.core.refs import SourceRef


class CaptureKind(StrEnum):
    image = "image"
    pdf = "pdf"
    text = "text"


class CaptureStatus(StrEnum):
    received = "received"
    extracting = "extracting"
    extracted = "extracted"
    failed = "failed"


class EventType(StrEnum):
    exam = "exam"
    midterm = "midterm"
    quiz = "quiz"
    assignment = "assignment"
    project = "project"
    lab = "lab"
    presentation = "presentation"
    deadline = "deadline"
    other = "other"


class EventStatus(StrEnum):
    candidate = "candidate"
    confirmed = "confirmed"
    rejected = "rejected"
    cancelled = "cancelled"


class Capture(Base):
    __tablename__ = "captures"
    __table_args__ = (
        enum_check("kind", CaptureKind),
        enum_check("status", CaptureStatus),
        CheckConstraint("length(text_content) <= 50000", name="text_content_length"),
        Index(
            "uq_captures_user_id_idempotency_key",
            "user_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courses.id", ondelete="SET NULL")
    )
    # The course material a capture was read from (M-21); null for the user's own captures.
    material_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("materials.id", ondelete="SET NULL")
    )
    kind: Mapped[CaptureKind] = mapped_column(StrEnumType(CaptureKind))
    storage_key: Mapped[str | None]  # null for text-only captures
    mime: Mapped[str | None]
    size_bytes: Mapped[int | None]
    page_count: Mapped[int | None]
    text_content: Mapped[str | None]
    source_url: Mapped[str | None]
    status: Mapped[CaptureStatus] = mapped_column(StrEnumType(CaptureStatus))
    error_code: Mapped[str | None]
    nothing_found_reason: Mapped[str | None]
    idempotency_key: Mapped[str | None]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class AcademicEvent(Base):
    __tablename__ = "academic_events"
    __table_args__ = (
        enum_check("type", EventType),
        enum_check("status", EventStatus),
        CheckConstraint("due_at IS NOT NULL OR start_at IS NOT NULL", name="has_date"),
        CheckConstraint("weight_pct BETWEEN 0 AND 100", name="weight_pct"),
        Index(
            "ix_academic_events_user_id_status_when",
            "user_id",
            "status",
            text("coalesce(due_at, start_at)"),
        ),
        Index(None, "user_id", "fingerprint"),
        Index(
            "uq_academic_events_user_id_ics_feed_id_ics_uid",
            "user_id",
            "ics_feed_id",
            "ics_uid",
            unique=True,
            postgresql_where=text("ics_uid IS NOT NULL"),
        ),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courses.id", ondelete="SET NULL")
    )
    capture_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("captures.id", ondelete="SET NULL")
    )
    ics_feed_id: Mapped[uuid.UUID | None]  # FK added with ics_feeds (V1)
    type: Mapped[EventType] = mapped_column(StrEnumType(EventType))
    title: Mapped[str]
    start_at: Mapped[datetime | None]
    end_at: Mapped[datetime | None]
    due_at: Mapped[datetime | None]
    all_day: Mapped[bool] = mapped_column(server_default=false())
    timezone: Mapped[str]
    location: Mapped[str | None]
    weight_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    status: Mapped[EventStatus] = mapped_column(StrEnumType(EventStatus))
    version: Mapped[int] = mapped_column(server_default=text("1"))
    # A candidate proposing a change to a confirmed event.
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("academic_events.id", ondelete="SET NULL")
    )
    possible_duplicate_of: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("academic_events.id", ondelete="SET NULL")
    )
    fingerprint: Mapped[str]
    source: Mapped[SourceRef] = mapped_column(PydanticJSON(SourceRef))
    field_confidence: Mapped[dict[str, float]] = mapped_column(
        PydanticJSON(dict[str, float]), server_default=text("'{}'")
    )
    ambiguity: Mapped[str | None]
    ics_uid: Mapped[str | None]
    calendar_mirror: Mapped[bool] = mapped_column(
        server_default=true()
    )  # false after a user delete
    gcal_event_id: Mapped[str | None]
    confirmed_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
