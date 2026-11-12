"""Capture API models (API.md 3.4)."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from studypilot.capture.models import CaptureKind, CaptureStatus, EventStatus, EventType
from studypilot.core.refs import SourceRef


class CaptureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: CaptureStatus
    kind: CaptureKind
    course_id: UUID | None
    mime: str | None
    size_bytes: int | None
    page_count: int | None
    error_code: str | None
    nothing_found_reason: str | None
    created_at: datetime


class CapturePage(BaseModel):
    items: list[CaptureOut]
    next_cursor: str | None


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: EventStatus
    type: EventType
    title: str
    course_id: UUID | None
    start_at: datetime | None
    end_at: datetime | None
    due_at: datetime | None
    all_day: bool
    timezone: str
    location: str | None
    weight_pct: Decimal | None
    source: SourceRef
    field_confidence: dict[str, float]
    ambiguity: str | None
    possible_duplicate_of: UUID | None
    supersedes_id: UUID | None


class CaptureDetail(CaptureOut):
    candidates: list[CandidateOut]
