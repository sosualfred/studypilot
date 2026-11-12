"""Materials event payloads (EVENTS.md 9)."""

from uuid import UUID

from pydantic import BaseModel

from studypilot.events import event_payload


@event_payload("MaterialUploaded", aggregate="material")
class MaterialUploaded(BaseModel):
    material_id: UUID
    course_id: UUID
    kind: str
    mime: str


@event_payload("AssignmentSubmitted", aggregate="material")
class AssignmentSubmitted(BaseModel):
    """An assignment marked submitted: integrity mode no longer guards it."""

    material_id: UUID
    course_id: UUID
