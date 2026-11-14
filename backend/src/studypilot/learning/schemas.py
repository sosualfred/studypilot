"""Learning API models (API.md 4): flashcards, requests for cards and the due queue."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from studypilot.learning.models import CardRequestStatus, CardType
from studypilot.materials.schemas import Citation

Side = Annotated[str, Field(min_length=1, max_length=2000, pattern=r"\S")]


class CardState(StrEnum):
    new = "new"  # never reviewed
    learning = "learning"
    review = "review"
    relearning = "relearning"  # forgotten, back on short steps


class FlashcardOut(BaseModel):
    id: UUID
    course_id: UUID
    topic_id: UUID | None  # None once its topic is deleted
    card_type: CardType
    front_md: str
    back_md: str
    chunk_ids: list[UUID]  # its sources, listed in `citations`; none for a card the user wrote
    state: CardState
    due_at: datetime
    last_review_at: datetime | None
    suspended: bool
    created_at: datetime


class CardRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    topic_id: UUID
    status: CardRequestStatus
    error_code: str | None  # once failed
    created_at: datetime


class TopicCardsOut(BaseModel):
    request: CardRequestOut | None  # the newest request
    cards: list[FlashcardOut]  # oldest first
    citations: list[Citation]  # every passage the cards cite


class DueCardsOut(BaseModel):
    cards: list[FlashcardOut]  # the most overdue first
    due_count: int  # all due cards, past `limit` too
    next_due_at: datetime | None  # when the next card falls due, once these are done
    citations: list[Citation]


class CardIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    front_md: Side
    back_md: Side


class CardPatch(BaseModel):
    """Omitted or null fields stay as they are."""

    model_config = ConfigDict(extra="forbid")

    front_md: Side | None = None
    back_md: Side | None = None
    suspended: bool | None = None


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: int = Field(ge=1, le=4)  # Again 1, Hard 2, Good 3, Easy 4
    duration_ms: int | None = Field(None, ge=0, le=3_600_000)  # front shown to rating
