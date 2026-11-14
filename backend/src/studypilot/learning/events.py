"""Learning event payloads (EVENTS.md 9)."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, Field

from studypilot.events import event_payload


@event_payload("CardsRequested", aggregate="topic")
class CardsRequested(BaseModel):
    request_id: UUID  # the card_requests row, status making
    course_id: UUID
    topic_id: UUID
    count: int


@event_payload("CardsCreated", aggregate="topic")
class CardsCreated(BaseModel):
    """New cards, written with their first FSRS state in the same transaction."""

    card_ids: list[UUID]
    topic_id: UUID
    course_id: UUID
    request_id: UUID | None = None  # None for a card the user wrote


@event_payload("CardsFailed", aggregate="topic")
class CardsFailed(BaseModel):
    request_id: UUID
    topic_id: UUID
    course_id: UUID
    reason_code: str  # budget_exhausted, model_unavailable, invalid_output or error


@event_payload("CardReviewed", aggregate="flashcard")
class CardReviewed(BaseModel):
    """The source of the FSRS projection: replay applies these in global_seq order."""

    card_id: UUID
    course_id: UUID
    rating: int = Field(ge=1, le=4)  # Again, Hard, Good, Easy
    reviewed_at: datetime
    duration_ms: int | None
    # The setting at review time, so a replay after a change schedules as the review did.
    desired_retention: Decimal
