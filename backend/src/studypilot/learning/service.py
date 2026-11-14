"""Learning public functions (API.md 4): flashcards, the due queue, reviews and the FSRS
projection, with its replay (EVENTS.md 6). Generated cards are in cards.py.

The projection runs inline: a review writes CardReviewed, its review log and the card's new
schedule in one transaction, so the due queue is current when the request returns. Replay
applies the same function to the events in global_seq order."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from fsrs import State
from sqlalchemy import delete, func, not_, select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.auth import service as auth
from studypilot.core.db import transaction
from studypilot.core.errors import NotFound
from studypilot.core.ids import new_id
from studypilot.core.time import utc_now
from studypilot.courses import service as courses
from studypilot.events import emit, history, new_event
from studypilot.learning import fsrs
from studypilot.learning.events import CardReviewed, CardsCreated
from studypilot.learning.models import CardRequest, CardType, Flashcard, ReviewLog
from studypilot.learning.schemas import (
    CardIn,
    CardPatch,
    CardRequestOut,
    CardState,
    DueCardsOut,
    FlashcardOut,
    ReviewIn,
    TopicCardsOut,
)
from studypilot.materials import service as materials


def card_out(row: Flashcard) -> FlashcardOut:
    last = row.fsrs_state["last_review"]
    return FlashcardOut(
        id=row.id,
        course_id=row.course_id,
        topic_id=row.topic_id,
        card_type=row.card_type,
        front_md=row.front_md,
        back_md=row.back_md,
        chunk_ids=row.chunk_ids,
        state=CardState(State(row.fsrs_state["state"]).name.lower()) if last else CardState.new,
        due_at=row.due_at,
        last_review_at=datetime.fromisoformat(last) if last else None,
        suspended=row.suspended,
        created_at=row.created_at,
    )


def new_card(
    user_id: UUID,
    course_id: UUID,
    topic_id: UUID,
    card_type: CardType,
    front_md: str,
    back_md: str,
    chunk_ids: Sequence[UUID],
) -> Flashcard:
    """A card with its first FSRS state, due now. It is made at the state's time, so replay
    rebuilds the state from the row."""
    card_id, now = new_id(), utc_now()
    return Flashcard(
        id=card_id,
        user_id=user_id,
        course_id=course_id,
        topic_id=topic_id,
        card_type=card_type,
        front_md=front_md,
        back_md=back_md,
        chunk_ids=list(chunk_ids),
        fsrs_state=fsrs.new_card(card_id, now),
        due_at=now,
        created_at=now,
    )


async def _card(db: AsyncSession, user_id: UUID, card_id: UUID, *, lock: bool = False) -> Flashcard:
    """A card of an active course, or 404."""
    query = select(Flashcard).where(Flashcard.id == card_id, Flashcard.user_id == user_id)
    card = await db.scalar(query.with_for_update() if lock else query)
    try:
        if card is not None:
            await courses.get_course(db, user_id, card.course_id)
    except NotFound:
        card = None
    if card is None:
        raise NotFound("Card not found.")
    return card


async def topic_cards(db: AsyncSession, user_id: UUID, topic_id: UUID) -> TopicCardsOut:
    """The topic's cards, oldest first, the newest request for more, and the passages the cards
    cite. 404 for a topic that is not the user's."""
    await courses.topic_brief(db, user_id, topic_id)
    request = await db.scalar(
        select(CardRequest)
        .where(CardRequest.user_id == user_id, CardRequest.topic_id == topic_id)
        .order_by(CardRequest.created_at.desc(), CardRequest.id.desc())
        .limit(1)
    )
    rows = list(
        await db.scalars(
            select(Flashcard)
            .where(Flashcard.user_id == user_id, Flashcard.topic_id == topic_id)
            .order_by(Flashcard.created_at, Flashcard.id)
        )
    )
    return TopicCardsOut(
        request=CardRequestOut.model_validate(request) if request else None,
        cards=[card_out(r) for r in rows],
        citations=await materials.citations(db, user_id, {c for r in rows for c in r.chunk_ids}),
    )


async def add_card(db: AsyncSession, user_id: UUID, topic_id: UUID, data: CardIn) -> Flashcard:
    """A card the user wrote on a topic, due now. Emits CardsCreated."""
    async with db.begin():
        course_id, _ = await courses.topic_brief(db, user_id, topic_id)
        front, back = data.front_md.strip(), data.back_md.strip()
        card = new_card(user_id, course_id, topic_id, CardType.qa, front, back, [])
        db.add(card)
        event = CardsCreated(card_ids=[card.id], topic_id=topic_id, course_id=course_id)
        await emit(db, new_event(event, aggregate_id=topic_id, user_id=user_id))
    return card


async def update_card(
    db: AsyncSession, user_id: UUID, card_id: UUID, patch: CardPatch
) -> Flashcard:
    """Edits a side or suspends the card. Its schedule stays."""
    async with db.begin():
        card = await _card(db, user_id, card_id)
        if patch.front_md is not None:
            card.front_md = patch.front_md.strip()
        if patch.back_md is not None:
            card.back_md = patch.back_md.strip()
        if patch.suspended is not None:
            card.suspended = patch.suspended
    return card


async def delete_card(db: AsyncSession, user_id: UUID, card_id: UUID) -> None:
    """The card and its review logs go. Its CardReviewed events stay; replay skips them."""
    async with db.begin():
        await db.delete(await _card(db, user_id, card_id))


async def due_cards(
    db: AsyncSession, user_id: UUID, course_id: UUID | None, limit: int
) -> DueCardsOut:
    """The cards due now in the user's active courses, or in one, the most overdue first; how
    many are due in all; and when the next one falls due. 404 for a course that is not the
    user's."""
    if course_id is None:
        course_ids = [c.id for c in await courses.list_courses(db, user_id)]
    else:
        course_ids = [(await courses.get_course(db, user_id, course_id)).id]
    now = utc_now()
    live = (
        Flashcard.user_id == user_id,
        Flashcard.course_id.in_(course_ids),
        not_(Flashcard.suspended),
    )
    due = (*live, Flashcard.due_at <= now)
    rows = list(
        await db.scalars(
            select(Flashcard).where(*due).order_by(Flashcard.due_at, Flashcard.id).limit(limit)
        )
    )
    count = await db.scalar(select(func.count()).select_from(Flashcard).where(*due))
    next_due = await db.scalar(
        select(func.min(Flashcard.due_at)).where(*live, Flashcard.due_at > now)
    )
    return DueCardsOut(
        cards=[card_out(r) for r in rows],
        due_count=count or 0,
        next_due_at=next_due,
        citations=await materials.citations(db, user_id, {c for r in rows for c in r.chunk_ids}),
    )


# The FSRS projection


def _apply(card: Flashcard, review: CardReviewed, event_id: UUID) -> ReviewLog:
    """A review moves the card's schedule on; returns its log. Live reviews and replay share it."""
    state, log = fsrs.review(
        card.fsrs_state,
        review.rating,
        review.reviewed_at,
        review.duration_ms,
        review.desired_retention,
    )
    card.fsrs_state, card.due_at = state, fsrs.due_at(state)
    return ReviewLog(
        event_id=event_id,
        user_id=card.user_id,
        flashcard_id=card.id,
        rating=review.rating,
        reviewed_at=review.reviewed_at,
        duration_ms=review.duration_ms,
        fsrs_log=log,
    )


async def review_card(db: AsyncSession, user_id: UUID, card_id: UUID, data: ReviewIn) -> Flashcard:
    """Records a review rated now: CardReviewed, its log and the card's next due time. The
    card's row lock keeps its reviews in event order, so replay applies them as they were."""
    async with db.begin():
        card = await _card(db, user_id, card_id, lock=True)
        review = CardReviewed(
            card_id=card.id,
            course_id=card.course_id,
            rating=data.rating,
            reviewed_at=utc_now(),
            duration_ms=data.duration_ms,
            desired_retention=await auth.desired_retention(db, user_id),
        )
        event = new_event(review, aggregate_id=card.id, user_id=user_id)
        db.add(_apply(card, review, event.event_id))
        await emit(db, event)
    return card


async def replay_fsrs(user_id: UUID) -> int:
    """Rebuilds every card's schedule and the review logs from the user's CardReviewed events,
    in global_seq order; returns the reviews applied. The cards stay locked until it commits, so
    a review sent meanwhile waits and then lands on the rebuilt state."""
    async with transaction() as db:
        query = select(Flashcard).where(Flashcard.user_id == user_id).with_for_update()
        cards = {c.id: c for c in await db.scalars(query)}
        await db.execute(delete(ReviewLog).where(ReviewLog.user_id == user_id))
        for c in cards.values():
            c.fsrs_state, c.due_at = fsrs.new_card(c.id, c.created_at), c.created_at
        applied = 0
        for event in await history(db, user_id, ["CardReviewed"]):
            review = event.payload_as(CardReviewed)
            if card := cards.get(review.card_id):  # a deleted card's reviews went with it
                db.add(_apply(card, review, event.event_id))
                applied += 1
    return applied
