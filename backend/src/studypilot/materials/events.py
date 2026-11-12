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


@event_payload("MaterialIndexed", aggregate="material")
class MaterialIndexed(BaseModel):
    material_id: UUID
    course_id: UUID
    chunk_count: int
    topic_ids: list[UUID] = []  # tagging arrives with M-06


@event_payload("MaterialFailed", aggregate="material")
class MaterialFailed(BaseModel):
    material_id: UUID
    course_id: UUID
    reason_code: str
