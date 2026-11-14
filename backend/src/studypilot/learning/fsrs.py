"""FSRS scheduling (ALGORITHMS.md 7) with py-fsrs. A card's schedule is `Card.to_dict()`; a review
moves it on. Pure, so the review endpoint and replay share it."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fsrs import Card, Rating, Scheduler
from fsrs.card import CardDict
from fsrs.review_log import ReviewLogDict

MAX_INTERVAL_DAYS = 365


def scheduler(desired_retention: Decimal) -> Scheduler:
    # Fuzz off: py-fsrs fuzzes with an unseeded random(), and replay must rebuild the same due
    # dates (CLAUDE.md rule 11).
    # ponytail: cards made together and rated alike fall due together; a fuzz seeded by the card
    # and the review would spread them.
    return Scheduler(
        desired_retention=float(desired_retention),
        maximum_interval=MAX_INTERVAL_DAYS,
        enable_fuzzing=False,
    )


def new_card(card_id: UUID, created_at: datetime) -> CardDict:
    """A card nobody has reviewed yet: due when it was made."""
    return Card(card_id=card_id.int, due=created_at.astimezone(UTC)).to_dict()


def review(
    state: CardDict,
    rating: int,
    at: datetime,
    duration_ms: int | None,
    desired_retention: Decimal,
) -> tuple[CardDict, ReviewLogDict]:
    """The card after a review rated Again 1, Hard 2, Good 3 or Easy 4, with its review log."""
    card, log = scheduler(desired_retention).review_card(
        Card.from_dict(state), Rating(rating), at.astimezone(UTC), duration_ms
    )
    return card.to_dict(), log.to_dict()


def due_at(state: CardDict) -> datetime:
    return datetime.fromisoformat(state["due"])
