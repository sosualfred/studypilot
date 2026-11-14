"""Learning tables (DATA_MODEL.md 7): flashcards with their FSRS schedule, review logs, and
requests for generated cards."""

import uuid
from datetime import datetime
from enum import StrEnum

from fsrs.card import CardDict
from fsrs.review_log import ReviewLogDict
from sqlalchemy import CheckConstraint, ForeignKey, Index, SmallInteger, text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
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


class CardType(StrEnum):
    qa = "qa"  # a question and its answer
    cloze = "cloze"  # a sentence with a term blanked out, and the term


class CardRequestStatus(StrEnum):
    making = "making"
    ready = "ready"
    failed = "failed"


class CardRequest(Base):
    """One request for a topic's cards (M-09): the passages retrieved for it and how it went."""

    __tablename__ = "card_requests"
    __table_args__ = (
        enum_check("status", CardRequestStatus),
        Index(None, "topic_id", "created_at"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    topic_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"))
    status: Mapped[CardRequestStatus] = mapped_column(StrEnumType(CardRequestStatus))
    count: Mapped[int]  # cards asked for
    chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))  # best first
    error_code: Mapped[str | None]  # once failed: budget_exhausted, invalid_output, ...
    created_at: Mapped[CreatedAt]
    updated_at: Mapped[UpdatedAt]


class Flashcard(Base):
    """A card and its schedule. `fsrs_state` and `due_at` are the FSRS projection: the review
    endpoint updates them with each CardReviewed, and replay rebuilds them from those events."""

    __tablename__ = "flashcards"
    __table_args__ = (
        enum_check("card_type", CardType),
        Index(None, "user_id", "due_at", postgresql_where=text("NOT suspended")),
        Index(None, "topic_id", "created_at"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    course_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("courses.id", ondelete="CASCADE"))
    # A deleted topic leaves its cards in the course.
    topic_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("topics.id", ondelete="SET NULL"))
    card_type: Mapped[CardType] = mapped_column(StrEnumType(CardType))
    front_md: Mapped[str]
    back_md: Mapped[str]
    # The passages it comes from; none for a card the user wrote.
    chunk_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    fsrs_state: Mapped[CardDict] = mapped_column(PydanticJSON(CardDict))  # Card.to_dict()
    due_at: Mapped[datetime]
    suspended: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[CreatedAt]  # the new card's due time; replay starts from it
    updated_at: Mapped[UpdatedAt]


class ReviewLog(Base):
    """One review, keyed by its CardReviewed event, so replay rebuilds the same rows."""

    __tablename__ = "review_logs"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 4", name="rating"),  # Again, Hard, Good, Easy
        Index(None, "user_id", "reviewed_at"),
        Index(None, "flashcard_id"),
    )

    event_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UserId]
    flashcard_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("flashcards.id", ondelete="CASCADE"))
    rating: Mapped[int] = mapped_column(SmallInteger)
    reviewed_at: Mapped[datetime]
    duration_ms: Mapped[int | None]
    fsrs_log: Mapped[ReviewLogDict] = mapped_column(PydanticJSON(ReviewLogDict))
