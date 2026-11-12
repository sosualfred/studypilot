"""Capture event payloads (EVENTS.md 9)."""

from uuid import UUID

from pydantic import BaseModel

from studypilot.capture.models import CaptureKind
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
