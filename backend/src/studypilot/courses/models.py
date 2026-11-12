"""Course tables, Phase 0 subset (DATA_MODEL.md 3)."""

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import ForeignKey, Numeric, UniqueConstraint, text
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
from studypilot.courses.schemas import GradeStep, LetterCutoff, TermInfo, TimeMgmtProfile


class AiPolicy(StrEnum):
    allowed = "allowed"
    limited = "limited"
    prohibited = "prohibited"
    unknown = "unknown"


class RoundingRule(StrEnum):
    none = "none"
    nearest_int = "nearest_int"
    half_up_1dp = "half_up_1dp"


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
