"""Materials API models (API.md 4): materials, topic suggestions, topic coverage, search,
topic notes and the course notes doc."""

import json
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from studypilot.materials.ai_schemas import CheckedParagraph, NoteAsk, ProposedTopic
from studypilot.materials.models import (
    AssignmentStatus,
    ChunkKind,
    MaterialKind,
    MaterialStatus,
    NoteDetail,
    NoteStatus,
)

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


class NotesRequest(NoteAsk):
    """A draft request: the length, and from the notes doc what the student asked and gave."""

    model_config = ConfigDict(extra="forbid")

    detail: NoteDetail = NoteDetail.short  # long: "More detail"


class NoteOut(BaseModel):
    id: UUID
    topic_id: UUID
    detail: NoteDetail
    status: NoteStatus
    error_code: str | None  # once failed
    paragraphs: list[CheckedParagraph]  # once ready; each cites chunks listed in `citations`
    created_at: datetime


class Citation(BaseModel):
    """A passage a note cites, with what the citation viewer shows: the material, its page or
    slide, the passage's box on the page (0 to 1, top-left) and its text."""

    chunk_id: UUID
    material_id: UUID
    material_title: str
    mime: str
    page_no: int | None
    slide_no: int | None
    heading_path: list[str]
    bbox: list[float] | None
    text: str


class TopicNotesOut(BaseModel):
    notes: list[NoteOut]  # newest first: per detail, the newest request and the newest ready note
    citations: list[Citation]  # every passage those notes cite


class NoteWithCitationsOut(BaseModel):
    note: NoteOut
    citations: list[Citation]  # every passage it cites


class NoteSeed(BaseModel):
    """A topic's section for a new doc: its heading and its newest ready note's paragraphs."""

    topic_id: UUID
    name: str
    week: int | None
    paragraphs: list[CheckedParagraph]


class CourseNotesOut(BaseModel):
    doc: dict[str, Any] | None  # Tiptap's JSON; null until the first save
    version: int  # 0 until the first save
    updated_at: datetime | None
    seed: list[NoteSeed]  # while there is no doc: each topic in order, to start one from
    citations: list[Citation]  # every passage the doc or the seed cites


DOC_MAX_CHARS = 2_000_000  # about 300,000 words of notes as Tiptap's JSON


class CourseNotesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc: dict[str, Any]
    version: int = Field(ge=0)  # the version the edits started from; 0 for a new doc

    @field_validator("doc")
    @classmethod
    def _a_doc(cls, doc: dict[str, Any]) -> dict[str, Any]:
        if doc.get("type") != "doc":
            raise ValueError("Expected a Tiptap document.")
        if len(json.dumps(doc)) > DOC_MAX_CHARS:
            raise ValueError("The notes are over 2 MB. Split them or remove large tables.")
        return doc


class CourseNotesSaved(BaseModel):
    version: int
    updated_at: datetime
