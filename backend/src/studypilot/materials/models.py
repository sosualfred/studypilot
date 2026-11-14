"""Materials (DATA_MODEL.md 5): uploaded course files, their chunks (M-05), the topics each
chunk covers (M-06), topic notes (M-08) and each course's notes doc (M-25)."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector  # pyright: ignore[reportMissingTypeStubs]
from sqlalchemy import REAL, CheckConstraint, Computed, ForeignKey, Index, UniqueConstraint
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column

from studypilot.ai.embeddings import DIMENSIONS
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
from studypilot.materials.ai_schemas import NoteAsk, NoteBody


class MaterialKind(StrEnum):
    lecture = "lecture"
    notes = "notes"
    assignment = "assignment"
    past_exam = "past_exam"
    worked_example = "worked_example"
    outline = "outline"
    reading = "reading"
    other = "other"


class AssignmentStatus(StrEnum):
    active = "active"
    submitted = "submitted"


class MaterialStatus(StrEnum):
    uploaded = "uploaded"
    ingesting = "ingesting"
    indexed = "indexed"
    failed = "failed"


class Material(Base):
    __tablename__ = "materials"
    __table_args__ = (
        enum_check("kind", MaterialKind),
        enum_check("assignment_status", AssignmentStatus),
        enum_check("status", MaterialStatus),
        CheckConstraint(
            "(kind = 'assignment') = (assignment_status IS NOT NULL)", name="assignment_has_status"
        ),
        Index(None, "user_id", "course_id", "created_at"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    kind: Mapped[MaterialKind] = mapped_column(StrEnumType(MaterialKind))
    assignment_status: Mapped[AssignmentStatus | None] = mapped_column(
        StrEnumType(AssignmentStatus)
    )
    title: Mapped[str]
    storage_key: Mapped[str]
    mime: Mapped[str]
    size_bytes: Mapped[int]
    page_count: Mapped[int | None]  # PDF pages or PPTX slides; DOCX and text have none
    status: Mapped[MaterialStatus] = mapped_column(StrEnumType(MaterialStatus))
    error_code: Mapped[str | None]
    parser_version: Mapped[str | None]  # the Docling version used (M-05)
    archived_at: Mapped[datetime | None]  # archived materials are hidden; their chunks stay
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class ChunkKind(StrEnum):
    content = "content"
    worked_example = "worked_example"
    past_exam = "past_exam"
    assignment = "assignment"
    outline = "outline"


class ParseMethod(StrEnum):
    docling = "docling"
    vision = "vision"  # page_transcriber's Markdown and LaTeX


class Chunk(Base):
    """A retrievable passage with its provenance (DATA_MODEL.md 5)."""

    __tablename__ = "chunks"
    __table_args__ = (
        enum_check("kind", ChunkKind),
        enum_check("parse_method", ParseMethod),
        UniqueConstraint("material_id", "ordinal"),
        Index(None, "user_id", "course_id", "kind"),
        Index(
            "ix_chunks_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index("ix_chunks_tsv", "tsv", postgresql_using="gin"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    material_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("materials.id", ondelete="CASCADE"))
    ordinal: Mapped[int]
    kind: Mapped[ChunkKind] = mapped_column(StrEnumType(ChunkKind))
    text: Mapped[str]
    token_count: Mapped[int]
    page_no: Mapped[int | None]
    slide_no: Mapped[int | None]
    heading_path: Mapped[list[str]] = mapped_column(server_default="{}")
    bbox: Mapped[list[float] | None] = mapped_column(JSONB)  # [x0, y0, x1, y1], 0 to 1
    parse_method: Mapped[ParseMethod] = mapped_column(StrEnumType(ParseMethod))
    embedding: Mapped[list[float]] = mapped_column(Vector(DIMENSIONS))
    tsv: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', text)", persisted=True)
    )
    created_at: Mapped[CreatedAt]


class ChunkTopic(Base):
    """A course topic a chunk covers (M-06), as topic_tagger judged it. `user_id` keeps the
    every-table rule and V2's row-level security simple."""

    __tablename__ = "chunk_topics"
    __table_args__ = (Index(None, "topic_id"),)

    chunk_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("chunks.id", ondelete="CASCADE"), primary_key=True
    )
    topic_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UserId]
    score: Mapped[float] = mapped_column(REAL)  # 1.0 the chunk's main topic, 0.5 a partial fit


class NoteDetail(StrEnum):
    short = "short"  # the default: 250 words or fewer
    long = "long"  # "More detail"


class NoteStatus(StrEnum):
    writing = "writing"
    ready = "ready"
    failed = "failed"


class Note(Base):
    """One request for a topic's notes and, once note_writer is done, its checked paragraphs
    (M-08). Each request is a row; the newest ready one of each detail is the one shown."""

    __tablename__ = "notes"
    __table_args__ = (
        enum_check("detail", NoteDetail),
        enum_check("status", NoteStatus),
        Index(None, "topic_id", "created_at"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    topic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"))
    detail: Mapped[NoteDetail] = mapped_column(StrEnumType(NoteDetail))
    status: Mapped[NoteStatus] = mapped_column(StrEnumType(NoteStatus))
    # The passages retrieved for it, best first. Citations must be among them.
    chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    body: Mapped[NoteBody | None] = mapped_column(PydanticJSON(NoteBody))  # once ready
    error_code: Mapped[str | None]  # once failed: budget_exhausted, model_unavailable, ...
    ask: Mapped[NoteAsk | None] = mapped_column(PydanticJSON(NoteAsk))  # M-25: from the doc
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class TopicNotes(Base):
    """A topic's notes doc (M-25, one per topic since M-26): Tiptap's JSON, which the student
    edits and drafts insert into. `version` goes up with each save, so a stale save is refused,
    not applied."""

    __tablename__ = "topic_notes"
    __table_args__ = (UniqueConstraint("user_id", "topic_id"),)

    id: Mapped[PK]
    user_id: Mapped[UserId]
    topic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"))
    doc: Mapped[dict[str, Any]] = mapped_column(JSONB)
    version: Mapped[int]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
