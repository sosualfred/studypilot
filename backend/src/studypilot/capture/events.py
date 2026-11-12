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
