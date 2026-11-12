"""Capture event payloads (EVENTS.md 9)."""

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel

from studypilot.capture.models import CaptureKind, EventType
from studypilot.events import event_payload


@event_payload("CaptureReceived", aggregate="capture")
class CaptureReceived(BaseModel):
    capture_id: UUID
    kind: CaptureKind
    course_id: UUID | None


@event_payload("DeadlineCaptured", aggregate="capture")
class DeadlineCaptured(BaseModel):
    capture_id: UUID
    candidate_ids: list[UUID]
    nothing_found_reason: str | None


@event_payload("CaptureFailed", aggregate="capture")
class CaptureFailed(BaseModel):
    capture_id: UUID
    reason_code: str


ChangeSource = Literal["user", "capture", "ics"]


@event_payload("DeadlineConfirmed", aggregate="academic_event")
class DeadlineConfirmed(BaseModel):
    academic_event_id: UUID
    version: int
    type: EventType
    title: str
    course_id: UUID | None
    start_at: datetime | None
    end_at: datetime | None
    due_at: datetime | None
    all_day: bool
    timezone: str
    weight_pct: Decimal | None


@event_payload("DeadlineChanged", aggregate="academic_event")
class DeadlineChanged(BaseModel):
    academic_event_id: UUID
    course_id: UUID | None
    version: int
    changes: dict[str, tuple[Any, Any]]  # field -> [old, new]
    source: ChangeSource


@event_payload("DeadlineCancelled", aggregate="academic_event")
class DeadlineCancelled(BaseModel):
    academic_event_id: UUID
    course_id: UUID | None
    version: int
    source: ChangeSource
