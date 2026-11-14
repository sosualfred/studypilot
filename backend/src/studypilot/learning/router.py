"""Learning API (API.md 4): flashcards, generated or written, the due queue and reviews."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from studypilot.auth.deps import DB, CurrentUser
from studypilot.core import ratelimit
from studypilot.learning import cards, service
from studypilot.learning.schemas import (
    CardIn,
    CardPatch,
    CardRequestOut,
    DueCardsOut,
    FlashcardOut,
    ReviewIn,
    TopicCardsOut,
)

router = APIRouter(tags=["learning"])


@router.post("/topics/{topic_id}/flashcards:generate", status_code=202)
async def generate_cards(auth: CurrentUser, topic_id: UUID, db: DB) -> CardRequestOut:
    """Make up to 10 cards on a topic from the passages of the course's materials tagged with it.
    Returns the request, `making`; CardsCreated or CardsFailed follows. 409 when no indexed
    material covers the topic yet."""
    ratelimit.hit(ratelimit.AI, "ai", str(auth.user.id))
    row = await cards.request_cards(db, auth.user.id, topic_id)
    return CardRequestOut.model_validate(row)


@router.get("/topics/{topic_id}/flashcards")
async def get_topic_cards(auth: CurrentUser, topic_id: UUID, db: DB) -> TopicCardsOut:
    """The topic's cards with the passages they cite, and the newest request for more."""
    async with db.begin():
        return await service.topic_cards(db, auth.user.id, topic_id)


@router.post("/topics/{topic_id}/flashcards", status_code=201)
async def add_card(auth: CurrentUser, topic_id: UUID, body: CardIn, db: DB) -> FlashcardOut:
    """A card you write yourself, due now. Emits CardsCreated."""
    return service.card_out(await service.add_card(db, auth.user.id, topic_id, body))


@router.get("/flashcards/due")
async def get_due_cards(
    auth: CurrentUser,
    db: DB,
    course_id: UUID | None = None,
    limit: Annotated[int, Query(ge=0, le=100)] = 50,
) -> DueCardsOut:
    """Cards due now, the most overdue first, in every active course or in `course_id`, with
    how many are due and when the next one is. `limit=0` returns the counts only."""
    async with db.begin():
        return await service.due_cards(db, auth.user.id, course_id, limit)


@router.post("/flashcards/{card_id}/review")
async def review_card(auth: CurrentUser, card_id: UUID, body: ReviewIn, db: DB) -> FlashcardOut:
    """Rate a review Again 1, Hard 2, Good 3 or Easy 4. Emits CardReviewed and returns the card
    with its next due time."""
    return service.card_out(await service.review_card(db, auth.user.id, card_id, body))


@router.patch("/flashcards/{card_id}")
async def update_card(auth: CurrentUser, card_id: UUID, body: CardPatch, db: DB) -> FlashcardOut:
    """Edit a side, or suspend the card so it leaves the due queue. The schedule stays."""
    return service.card_out(await service.update_card(db, auth.user.id, card_id, body))


@router.delete("/flashcards/{card_id}", status_code=204)
async def delete_card(auth: CurrentUser, card_id: UUID, db: DB) -> Response:
    """The card and its review history go."""
    await service.delete_card(db, auth.user.id, card_id)
    return Response(status_code=204)
