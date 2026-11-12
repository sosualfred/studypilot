"""Course tables, grading schemes and results (DATA_MODEL.md 3)."""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import CITEXT
from sqlalchemy.orm import Mapped, mapped_column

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
from studypilot.courses.schemas import (
    AiPolicy,
    ComponentKind,
    GradeStep,
    LetterCutoff,
    OutlineStatus,
    ResultSource,
    RoundingRule,
    TermInfo,
    TimeMgmtProfile,
    TopicSource,
)


class InstitutionProfile(Base):
    """Reference data. `user_id` NULL marks a built-in profile (seeded: concordia)."""

    __tablename__ = "institution_profiles"
    __table_args__ = (UniqueConstraint("user_id", "key", postgresql_nulls_not_distinct=True),)

    id: Mapped[PK]
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    key: Mapped[str]
    name: Mapped[str]
    grading_scale: Mapped[list[GradeStep]] = mapped_column(PydanticJSON(list[GradeStep]))
    default_cutoffs: Mapped[list[LetterCutoff]] = mapped_column(PydanticJSON(list[LetterCutoff]))
    time_management: Mapped[TimeMgmtProfile] = mapped_column(PydanticJSON(TimeMgmtProfile))
    default_timezone: Mapped[str]
    terms: Mapped[list[TermInfo]] = mapped_column(
        PydanticJSON(list[TermInfo]), server_default=text("'[]'")
    )


class Course(Base):
    __tablename__ = "courses"
    __table_args__ = (
        UniqueConstraint("user_id", "code", "term"),
        enum_check("ai_policy", AiPolicy),
        enum_check("rounding_rule", RoundingRule),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    institution_profile_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("institution_profiles.id"))
    code: Mapped[str] = mapped_column(CITEXT)  # "SOEN 6441"
    title: Mapped[str | None]
    term: Mapped[str]  # "2027-winter"
    credits: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    target_letter: Mapped[str | None]
    ai_policy: Mapped[AiPolicy] = mapped_column(StrEnumType(AiPolicy), server_default="unknown")
    ai_policy_text: Mapped[str | None]
    letter_cutoffs: Mapped[list[LetterCutoff] | None] = mapped_column(
        PydanticJSON(list[LetterCutoff])
    )
    rounding_rule: Mapped[RoundingRule] = mapped_column(
        StrEnumType(RoundingRule), server_default="none"
    )
    allowed_aids: Mapped[str | None]
    color: Mapped[str | None]
    archived_at: Mapped[datetime | None]
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class GradeComponent(Base):
    """One line of a course's grading scheme. Non-bonus weights sum to 100 (checked on save)."""

    __tablename__ = "grade_components"
    __table_args__ = (
        enum_check("kind", ComponentKind),
        CheckConstraint("weight_pct >= 0", name="weight_pct"),
        CheckConstraint("item_count >= 1", name="item_count"),
        CheckConstraint("drop_lowest >= 0 AND drop_lowest < item_count", name="drop_lowest"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    name: Mapped[str]
    kind: Mapped[ComponentKind] = mapped_column(StrEnumType(ComponentKind))
    weight_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    item_count: Mapped[int] = mapped_column(server_default="1")
    drop_lowest: Mapped[int] = mapped_column(server_default="0")
    is_bonus: Mapped[bool] = mapped_column(server_default=false())
    notes: Mapped[str | None]
    position: Mapped[int] = mapped_column(server_default="0")
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class AssessmentResult(Base):
    """A mark for item `item_index` (1 to item_count) of a component."""

    __tablename__ = "assessment_results"
    __table_args__ = (
        UniqueConstraint("component_id", "item_index"),
        enum_check("source", ResultSource),
        CheckConstraint("item_index >= 1", name="item_index"),
        CheckConstraint("score >= 0", name="score"),
        CheckConstraint("max_score > 0", name="max_score"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    component_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("grade_components.id", ondelete="CASCADE")
    )
    item_index: Mapped[int]
    item_label: Mapped[str | None]  # "A2", "Midterm"
    score: Mapped[Decimal] = mapped_column(Numeric(8, 3))
    max_score: Mapped[Decimal] = mapped_column(Numeric(8, 3))
    source: Mapped[ResultSource] = mapped_column(StrEnumType(ResultSource), server_default="manual")
    recorded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class OutlineRecord(Base):
    """An uploaded outline and its extraction (M-02). `result` is the model's OutlineExtraction,
    kept as returned, plus code's warnings; nothing reaches the course until confirm."""

    __tablename__ = "outline_extractions"
    __table_args__ = (enum_check("status", OutlineStatus),)

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    storage_key: Mapped[str]
    page_count: Mapped[int]
    status: Mapped[OutlineStatus] = mapped_column(StrEnumType(OutlineStatus))
    result: Mapped[dict[str, Any] | None]
    error: Mapped[str | None]  # a reason code, as for captures
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class Topic(Base):
    __tablename__ = "topics"
    __table_args__ = (
        enum_check("source", TopicSource),
        Index("uq_topics_course_id_lower_name", "course_id", func.lower(text("name")), unique=True),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"))
    name: Mapped[str]
    description: Mapped[str | None]
    week: Mapped[int | None]
    position: Mapped[int] = mapped_column(server_default="0")
    source: Mapped[TopicSource] = mapped_column(StrEnumType(TopicSource))
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class LearningObjective(Base):
    __tablename__ = "learning_objectives"

    id: Mapped[PK]
    user_id: Mapped[UserId]
    topic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"))
    text: Mapped[str]
    position: Mapped[int] = mapped_column(server_default="0")
