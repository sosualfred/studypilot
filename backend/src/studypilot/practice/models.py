"""Practice tables (DATA_MODEL.md 6): generated questions, their topics, and the requests that
make them (M-10)."""

import uuid
from enum import StrEnum

from pgvector.sqlalchemy import Vector  # pyright: ignore[reportMissingTypeStubs]
from sqlalchemy import REAL, ForeignKey, Index
from sqlalchemy.dialects.postgresql import ARRAY, UUID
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
from studypilot.practice.ai_schemas import AnswerKey, QuestionItem, VerificationRecord


class QuestionFormat(StrEnum):
    mcq = "mcq"
    multi = "multi"
    tf = "tf"
    short = "short"
    math = "math"
    long = "long"  # V1 from here on
    essay = "essay"
    code_trace = "code_trace"
    code_write = "code_write"
    uml = "uml"


class Difficulty(StrEnum):
    recall = "recall"
    apply = "apply"
    analyze = "analyze"


class QuestionStatus(StrEnum):
    draft = "draft"
    active = "active"  # verified; may be served
    quarantined = "quarantined"  # failed verification twice; never served (PRA-5)
    flagged = "flagged"
    retired = "retired"


class VerifiedBy(StrEnum):
    verifier = "verifier"
    user = "user"  # approved from quarantine (M-14)


class RequestStatus(StrEnum):
    generating = "generating"
    ready = "ready"  # a question was stored, active or quarantined
    failed = "failed"


class Question(Base):
    """A generated question with its key. `answer_key` never leaves the API before the rules
    allow (ALGORITHMS.md 10)."""

    __tablename__ = "questions"
    __table_args__ = (
        enum_check("format", QuestionFormat),
        enum_check("difficulty", Difficulty),
        enum_check("status", QuestionStatus),
        enum_check("verified_by", VerifiedBy),
        Index(None, "user_id", "course_id", "status"),
        Index(None, "user_id", "stem_mask_hash"),  # the gate's numbers-only check
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    format: Mapped[QuestionFormat] = mapped_column(StrEnumType(QuestionFormat))
    difficulty: Mapped[Difficulty] = mapped_column(StrEnumType(Difficulty))
    item: Mapped[QuestionItem] = mapped_column(PydanticJSON(QuestionItem))
    answer_key: Mapped[AnswerKey] = mapped_column(PydanticJSON(AnswerKey))
    structural_signature: Mapped[str]  # normalized (novelty.signature_key)
    stem_mask_hash: Mapped[str]  # sha256 of the stem and options, numbers masked
    # ponytail: no HNSW index; the gate scans a course's recent items exactly. Add one when a
    # course holds thousands.
    embedding: Mapped[list[float]] = mapped_column(Vector(DIMENSIONS))
    status: Mapped[QuestionStatus] = mapped_column(StrEnumType(QuestionStatus))
    verification: Mapped[VerificationRecord] = mapped_column(PydanticJSON(VerificationRecord))
    verified_by: Mapped[VerifiedBy | None] = mapped_column(StrEnumType(VerifiedBy))
    difficulty_rating: Mapped[int]  # Elo item difficulty (ALGORITHMS.md 3)
    source_chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    source_note_text: Mapped[str | None]  # the student's notes it cites, as it saw them (M-27)
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class QuestionTopic(Base):
    __tablename__ = "question_topics"
    __table_args__ = (Index(None, "topic_id"),)

    question_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True
    )
    topic_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[UserId]
    weight: Mapped[float] = mapped_column(REAL)  # a question's weights sum to 1


class QuestionRequest(Base):
    """One request for a question on a topic (M-10): the passages retrieved for it and how it
    went."""

    __tablename__ = "question_requests"
    __table_args__ = (
        enum_check("format", QuestionFormat),
        enum_check("difficulty", Difficulty),
        enum_check("status", RequestStatus),
        Index(None, "topic_id", "created_at"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    topic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"))
    format: Mapped[QuestionFormat] = mapped_column(StrEnumType(QuestionFormat))
    difficulty: Mapped[Difficulty] = mapped_column(StrEnumType(Difficulty))
    status: Mapped[RequestStatus] = mapped_column(StrEnumType(RequestStatus))
    chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))  # best first
    question_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("questions.id", ondelete="SET NULL")
    )
    error_code: Mapped[str | None]  # once failed: budget_exhausted, not_novel, ...
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]
