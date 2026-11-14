"""FSRS scheduling (ALGORITHMS.md 7): golden dates from py-fsrs 6.3.2 at retention 0.90, the
365-day cap, the retention setting, and replays that rebuild the same state."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from fsrs.card import CardDict
from hypothesis import given
from hypothesis import strategies as st

from studypilot.learning import fsrs

CARD = UUID("0193a9c2-0000-7000-8000-000000000001")
MADE = datetime(2026, 11, 2, 15, 0, tzinfo=UTC)
RETENTION = Decimal("0.90")


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


def run(ratings: list[int], retention: Decimal = RETENTION) -> list[CardDict]:
    """Each rating given when the card falls due; the states after each review."""
    state, states = fsrs.new_card(CARD, MADE), []
    for rating in ratings:
        state, _ = fsrs.review(state, rating, fsrs.due_at(state), None, retention)
        states.append(state)
    return states


def test_a_new_card_is_due_when_it_is_made() -> None:
    state = fsrs.new_card(CARD, MADE.astimezone(ZoneInfo("America/Toronto")))
    assert fsrs.due_at(state) == MADE
    assert (state["last_review"], state["stability"], state["card_id"]) == (None, None, CARD.int)


def test_a_scripted_sequence_matches_py_fsrs() -> None:
    # Good, Good, Good, Again, Good, Easy, each when due.
    states = run([3, 3, 3, 1, 3, 4])
    assert [fsrs.due_at(s) for s in states] == [
        at("2026-11-02T15:10"),  # learning step 2 of 2
        at("2026-11-04T15:10"),  # graduated
        at("2026-11-15T15:10"),
        at("2026-11-15T15:20"),  # relearning
        at("2026-11-17T15:20"),
        at("2026-11-25T15:20"),
    ]
    assert [s["state"] for s in states] == [1, 2, 2, 3, 2, 2]  # Learning, Review, Relearning


def test_the_review_log_records_the_rating_time_and_duration() -> None:
    state = fsrs.new_card(CARD, MADE)
    when = MADE + timedelta(minutes=3)
    _, log = fsrs.review(state, 2, when.astimezone(ZoneInfo("America/Toronto")), 4200, RETENTION)
    assert log == {
        "card_id": CARD.int,
        "rating": 2,
        "review_datetime": when.isoformat(),
        "review_duration": 4200,
    }


def test_a_higher_retention_gives_shorter_intervals_up_to_365_days() -> None:
    def interval(retention: str) -> timedelta:
        last = run([4, 4], Decimal(retention))[-1]
        assert last["last_review"] is not None
        return fsrs.due_at(last) - datetime.fromisoformat(last["last_review"])

    assert interval("0.95") == timedelta(days=14)
    assert interval("0.90") == timedelta(days=66)
    assert interval("0.80") == timedelta(days=fsrs.MAX_INTERVAL_DAYS)  # capped
    last = run([4] * 12)[-1]
    assert last["last_review"] is not None
    assert fsrs.due_at(last) - datetime.fromisoformat(last["last_review"]) == timedelta(days=365)


@given(
    st.lists(
        st.tuples(st.integers(1, 4), st.integers(0, 60 * 24 * 400)),  # rating, minutes later
        max_size=25,
    )
)
def test_replaying_the_same_reviews_rebuilds_the_same_state(reviews: list[tuple[int, int]]) -> None:
    def replay() -> CardDict:
        state, when = fsrs.new_card(CARD, MADE), MADE
        for rating, minutes in reviews:
            when += timedelta(minutes=minutes)
            # Stored as JSON between reviews, as in flashcards.fsrs_state.
            state = json.loads(json.dumps(fsrs.review(state, rating, when, None, RETENTION)[0]))
            last = datetime.fromisoformat(state["last_review"] or "")
            assert fsrs.due_at(state) - last <= timedelta(days=fsrs.MAX_INTERVAL_DAYS)
        return state

    assert replay() == replay()
