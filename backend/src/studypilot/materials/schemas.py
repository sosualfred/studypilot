"""Materials API models (API.md 4): materials, topic suggestions and topic coverage."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from studypilot.materials.ai_schemas import ProposedTopic
from studypilot.materials.models import AssignmentStatus, ChunkKind, MaterialKind, MaterialStatus

Title = Annotated[str, Field(min_length=1, max_length=200)]


class MaterialOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    course_id: UUID
    kind: MaterialKind
    assignment_status: AssignmentStatus | None
    title: str
    mime: str
    size_bytes: int
    page_count: int | None
    status: MaterialStatus
    error_code: str | None
    created_at: datetime


class MaterialPatch(BaseModel):
    """Omitted fields stay. An assignment always has a status: it defaults to active, and other
    kinds have none."""

    model_config = ConfigDict(extra="forbid")

    kind: MaterialKind | None = None
    assignment_status: AssignmentStatus | None = None
    title: Title | None = None


class TopicSuggestionsOut(BaseModel):
    topics: list[ProposedTopic]  # nothing is saved; the user adds the ones they keep


class TopicChunkCount(BaseModel):
    topic_id: UUID
    chunk_count: int


class UntaggedChunk(BaseModel):
    id: UUID
    material_id: UUID
    material_title: str
    page_no: int | None
    slide_no: int | None
    heading_path: list[str]
    preview: str  # the first 200 characters


class TopicCoverageOut(BaseModel):
    """Tagging of the chunks of the course's indexed, unarchived materials."""

    chunk_count: int
    tagged_count: int
    topics: list[TopicChunkCount]  # topics with at least one chunk
    untagged: list[UntaggedChunk]  # the first 100, in reading order


class SearchHit(BaseModel):
    """A retrieved chunk with what a citation needs: its material and page or slide (M-07)."""

    chunk_id: UUID
    material_id: UUID
    material_title: str
    kind: ChunkKind
    page_no: int | None
    slide_no: int | None
    heading_path: list[str]
    text: str
    score: float  # reciprocal rank fusion, for ordering only
