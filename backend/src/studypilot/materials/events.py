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
    topic_ids: list[UUID] = []  # the topics its chunks are tagged with (M-06)


@event_payload("MaterialFailed", aggregate="material")
class MaterialFailed(BaseModel):
    material_id: UUID
    course_id: UUID
    reason_code: str


@event_payload("ChunksTagged", aggregate="course")
class ChunksTagged(BaseModel):
    """The course's chunks were tagged with topics just added (materials.retag_new_topics)."""

    course_id: UUID
    topic_ids: list[UUID]
    chunk_count: int  # chunks that got one of these topics


@event_payload("NotesRequested", aggregate="topic")
class NotesRequested(BaseModel):
    request_id: UUID  # the notes row, status writing
    topic_id: UUID
    course_id: UUID


@event_payload("NotesGenerated", aggregate="topic")
class NotesGenerated(BaseModel):
    note_id: UUID
    topic_id: UUID
    course_id: UUID


@event_payload("NotesFailed", aggregate="topic")
class NotesFailed(BaseModel):
    note_id: UUID
    topic_id: UUID
    course_id: UUID
    reason_code: str  # budget_exhausted, model_unavailable, invalid_output or error
