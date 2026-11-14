"""Flashcards (M-09): generated cards and their check, the due queue against py-fsrs for a
scripted review sequence, replay rebuilding the live state, and the cards API. Offline: a fake
stands in for run_structured, the query embedding is faked, and the review clock is scripted."""

from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

import httpx
import pytest
from fsrs import Card, Rating, Scheduler
from sqlalchemy import select

from studypilot.core.db import transaction
from studypilot.core.errors import BudgetExhausted
from studypilot.learning import consumers, service
from studypilot.learning.ai_schemas import FlashcardBatch, FlashcardDraft
from studypilot.learning.models import Flashcard, ReviewLog
from studypilot.materials import service as materials
from studypilot.materials.models import AssignmentStatus, MaterialKind

from .events_harness import assert_emitted, drain
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other
from .test_notes import course_with_topics, tag
from .test_retrieval import add_material, vec
from .test_topics import FakeModel

pytestmark = pytest.mark.usefixtures("dbos_worker")

T0 = datetime(2026, 11, 2, 15, 0, tzinfo=UTC)


@pytest.fixture
async def model(monkeypatch: pytest.MonkeyPatch) -> FakeModel:
    await drain()  # events earlier modules left in the outbox must not take this test's outputs
    monkeypatch.setattr(materials, "embed_query", lambda q: vec(1.0))
    fake = FakeModel()
    monkeypatch.setattr(consumers, "run_structured", fake)
    return fake


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> list[datetime]:
    """The learning service's now: set clock[0]."""
    now = [T0]
    monkeypatch.setattr(service, "utc_now", lambda: now[0])
    return now


def card(
    front: str, back: str, sources: list[int], card_type: Literal["qa", "cloze"] = "qa"
) -> FlashcardDraft:
    return FlashcardDraft(card_type=card_type, front_md=front, back_md=back, sources=sources)


async def generate(client: httpx.AsyncClient, csrf: dict[str, str], topic: UUID) -> dict[str, Any]:
    r = await client.post(f"/api/topics/{topic}/flashcards:generate", headers=csrf)
    assert r.status_code == 202, r.text
    return r.json()


async def add(client: httpx.AsyncClient, csrf: dict[str, str], topic: UUID, front: str) -> str:
    body = {"front_md": front, "back_md": "An answer."}
    r = await client.post(f"/api/topics/{topic}/flashcards", json=body, headers=csrf)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_cards_are_made_from_the_topics_passages_and_checked(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course, debt, _ = await course_with_topics(client, csrf)
    cost, interest = await add_material(
        course,
        MaterialKind.lecture,
        ("Technical debt is the cost of rework later.", 1, vec(1.0)),
        ("Interest is the extra effort each change costs.", 2, vec(1.0, 1.0)),
        title="Week 3",
    )
    [active] = await add_material(
        course,
        MaterialKind.assignment,
        ("Assignment 2: measure the debt of this program.", 1, vec(1.0)),
        assignment_status=AssignmentStatus.active,
    )
    await tag(debt, cost, interest, active)

    model.outputs = [
        FlashcardBatch(
            cards=[
                card("What is technical debt?", "The cost of rework later.", [1]),
                card("Technical ____ is the cost of rework later.", "debt", [1], "cloze"),
                card("A cloze without its gap.", "debt", [1], "cloze"),
                card("What does interest cost?", "Effort — on each change.", [2, 2, 1]),
                card("An uncited card?", "Yes.", []),
                card("Cites a passage it was not given?", "Yes.", [3]),
                card("  what is technical   DEBT? ", "A repeat of the first.", [1]),
                card("A card with no back?", " ", [1]),
            ]
        )
    ]
    request = await generate(client, csrf, debt)
    assert (request["topic_id"], request["status"]) == (str(debt), "making")
    await assert_emitted("CardsRequested", request_id=request["id"], count=10)
    await drain()
    created = await assert_emitted("CardsCreated", request_id=request["id"], topic_id=str(debt))

    # Only the topic's passages, the active assignment left out, nearest first.
    [prompt] = model.prompts
    assert "Topic: Technical debt\nObjective: Define technical debt\n" in prompt
    assert "Make up to 10 cards." in prompt
    assert "[C1] Week 3 · page 1\nTechnical debt is the cost" in prompt
    assert "[C2] Week 3 · page 2\nInterest is the extra effort" in prompt
    assert "Assignment 2" not in prompt
    assert "already has" not in prompt

    r = await client.get(f"/api/topics/{debt}/flashcards")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["request"]["id"], body["request"]["status"]) == (request["id"], "ready")
    cards = body["cards"]
    assert [(c["card_type"], c["front_md"], c["back_md"], c["chunk_ids"]) for c in cards] == [
        ("qa", "What is technical debt?", "The cost of rework later.", [str(cost)]),
        ("cloze", "Technical ____ is the cost of rework later.", "debt", [str(cost)]),
        ("qa", "What does interest cost?", "Effort, on each change.", [str(interest), str(cost)]),
    ]
    assert created.payload["card_ids"] == [c["id"] for c in cards]
    assert {(c["state"], c["last_review_at"], c["suspended"]) for c in cards} == {
        ("new", None, False)
    }
    assert all(c["due_at"] == c["created_at"] for c in cards)  # new cards are due at once
    assert [c["chunk_id"] for c in body["citations"]] == [str(cost), str(interest)]

    # More cards: the prompt lists the topic's cards, and a repeat is dropped.
    model.outputs = [
        FlashcardBatch(
            cards=[
                card("What is technical debt?", "Again.", [1]),
                card("Who pays the interest?", "The team.", [2]),
            ]
        )
    ]
    await generate(client, csrf, debt)
    await drain()
    assert "Cards the student already has\n" in model.prompts[1]
    assert "- What does interest cost?\n" in model.prompts[1]
    r = await client.get(f"/api/topics/{debt}/flashcards")
    fronts = [c["front_md"] for c in r.json()["cards"]]
    assert (len(fronts), fronts[-1]) == (4, "Who pays the interest?")


async def test_a_failed_run_or_a_batch_with_no_card_left_fails_the_request(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course, debt, testing = await course_with_topics(client, csrf)
    chunks = await add_material(
        course, MaterialKind.lecture, ("Technical debt is rework.", 1, vec(1.0))
    )
    await tag(debt, *chunks)
    model.outputs = [BudgetExhausted("cards"), FlashcardBatch(cards=[card("Uncited?", "Yes.", [])])]
    budget = await generate(client, csrf, debt)
    await drain()
    await assert_emitted("CardsFailed", request_id=budget["id"], reason_code="budget_exhausted")
    empty = await generate(client, csrf, debt)
    await drain()
    await assert_emitted("CardsFailed", request_id=empty["id"], reason_code="invalid_output")
    body = (await client.get(f"/api/topics/{debt}/flashcards")).json()
    assert body["cards"] == []
    assert {k: body["request"][k] for k in ("id", "status", "error_code")} == {
        "id": empty["id"],
        "status": "failed",
        "error_code": "invalid_output",
    }
    r = await client.post(f"/api/topics/{testing}/flashcards:generate", headers=csrf)
    assert r.status_code == 409, r.text  # no material covers Testing


async def test_the_due_queue_matches_py_fsrs_for_a_scripted_review_sequence(
    client: httpx.AsyncClient, csrf: dict[str, str], clock: list[datetime]
) -> None:
    course, debt, _ = await course_with_topics(client, csrf)
    a, b = await add(client, csrf, debt, "Define debt"), await add(client, csrf, debt, "Interest")
    # py-fsrs on its own, at the default retention, given the same reviews.
    scheduler = Scheduler(desired_retention=0.9, maximum_interval=365, enable_fuzzing=False)
    expected = {a: Card(card_id=1, due=T0), b: Card(card_id=2, due=T0)}

    async def due(at: datetime) -> tuple[list[str], int, datetime | None]:
        clock[0] = at
        r = await client.get("/api/flashcards/due", params={"course_id": str(course)})
        assert r.status_code == 200, r.text
        body = r.json()
        later = body["next_due_at"] and datetime.fromisoformat(body["next_due_at"])
        return [c["id"] for c in body["cards"]], body["due_count"], later

    async def review(card_id: str, rating: Rating, minutes: float) -> dict[str, Any]:
        clock[0] = at = T0 + timedelta(minutes=minutes)
        body = {"rating": int(rating), "duration_ms": 1500}
        r = await client.post(f"/api/flashcards/{card_id}/review", json=body, headers=csrf)
        assert r.status_code == 200, r.text
        expected[card_id], _ = scheduler.review_card(expected[card_id], rating, at)
        assert datetime.fromisoformat(r.json()["due_at"]) == expected[card_id].due
        assert datetime.fromisoformat(r.json()["last_review_at"]) == at
        return r.json()

    assert await due(T0) == ([a, b], 2, None)  # new cards, due when made
    assert (await review(a, Rating.Good, 1))["state"] == "learning"  # 10 min step
    await review(b, Rating.Again, 2)  # 1 min step
    assert await due(T0 + timedelta(minutes=5)) == ([b], 1, expected[a].due)
    await review(b, Rating.Good, 5)
    assert (await review(a, Rating.Good, 12))["state"] == "review"  # graduated
    await review(b, Rating.Easy, 16)
    first, second = sorted([a, b], key=lambda c: expected[c].due)
    assert await due(T0 + timedelta(days=1)) == ([], 0, expected[first].due)
    assert await due(expected[first].due) == ([first], 1, expected[second].due)
    lapsed = await review(a, Rating.Again, (expected[a].due - T0) / timedelta(minutes=1))
    assert lapsed["state"] == "relearning"
    async with transaction() as db:
        logs = list(await db.scalars(select(ReviewLog).where(ReviewLog.flashcard_id == UUID(a))))
    assert [(log.rating, log.duration_ms) for log in logs] == [(3, 1500), (3, 1500), (1, 1500)]


async def snapshot(user_id: UUID) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]:
    async with transaction() as db:
        cards = await db.scalars(
            select(Flashcard).where(Flashcard.user_id == user_id).order_by(Flashcard.id)
        )
        logs = await db.scalars(
            select(ReviewLog).where(ReviewLog.user_id == user_id).order_by(ReviewLog.reviewed_at)
        )
        return (
            [(c.id, c.fsrs_state, c.due_at) for c in cards],
            [
                (r.event_id, r.flashcard_id, r.rating, r.reviewed_at, r.duration_ms, r.fsrs_log)
                for r in logs
            ],
        )


async def test_replay_rebuilds_the_live_state(
    client: httpx.AsyncClient, csrf: dict[str, str], clock: list[datetime]
) -> None:
    _, debt, testing = await course_with_topics(client, csrf)
    one, two = await add(client, csrf, debt, "One"), await add(client, csrf, debt, "Two")
    gone = await add(client, csrf, testing, "Deleted later")
    # (card, rating, minutes after T0). The setting changes before the fifth review: replay
    # schedules each review at the retention it was made with.
    plan = [(one, 3, 1), (two, 2, 2), (gone, 4, 3), (one, 3, 15)]
    plan += [(two, 1, 1440), (one, 1, 4320), (two, 3, 4330), (one, 3, 4340)]
    for i, (card_id, rating, minutes) in enumerate(plan):
        if i == 4:
            body = {"desired_retention": "0.80"}
            assert (await client.patch("/api/settings", json=body, headers=csrf)).status_code == 200
        clock[0] = T0 + timedelta(minutes=minutes)
        r = await client.post(
            f"/api/flashcards/{card_id}/review", json={"rating": rating}, headers=csrf
        )
        assert r.status_code == 200, r.text
    await assert_emitted("CardReviewed", card_id=one, rating=3, desired_retention="0.80")
    assert (await client.delete(f"/api/flashcards/{gone}", headers=csrf)).status_code == 204
    async with transaction() as db:
        user_id = await db.scalar(select(Flashcard.user_id).where(Flashcard.id == UUID(one)))
    assert user_id is not None

    live = await snapshot(user_id)
    assert len(live[0]) == 2
    assert len(live[1]) == 7  # the deleted card's review went with it
    assert await service.replay_fsrs(user_id) == 7
    assert await snapshot(user_id) == live


async def test_cards_can_be_edited_suspended_and_deleted_and_are_scoped(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle
) -> None:
    course, debt, _ = await course_with_topics(client, csrf)
    body = {"front_md": " Define debt ", "back_md": "Rework later."}
    r = await client.post(f"/api/topics/{debt}/flashcards", json=body, headers=csrf)
    assert r.status_code == 201, r.text
    made = r.json()
    assert (made["card_type"], made["front_md"], made["chunk_ids"]) == ("qa", "Define debt", [])
    await assert_emitted("CardsCreated", card_ids=[made["id"]], request_id=None)
    path = f"/api/flashcards/{made['id']}"

    r = await client.patch(path, json={"back_md": "Rework.", "suspended": True}, headers=csrf)
    assert r.status_code == 200, r.text
    assert (r.json()["front_md"], r.json()["back_md"], r.json()["suspended"]) == (
        "Define debt",
        "Rework.",
        True,
    )
    due = (await client.get("/api/flashcards/due", params={"course_id": str(course)})).json()
    assert (due["cards"], due["due_count"], due["next_due_at"]) == ([], 0, None)
    await client.patch(path, json={"suspended": False}, headers=csrf)
    due = (await client.get("/api/flashcards/due", params={"limit": 0})).json()
    assert (due["cards"], due["due_count"]) == ([], 1)  # limit 0: the counts only

    for bad in ({"rating": 0}, {"rating": 5}, {"rating": 3, "duration_ms": -1}, {}):
        assert (await client.post(f"{path}/review", json=bad, headers=csrf)).status_code == 422
    for bad in ({"front_md": "  "}, {"due_at": "2027-01-01T00:00:00Z"}):
        assert (await client.patch(path, json=bad, headers=csrf)).status_code == 422
    assert (await client.get("/api/flashcards/due", params={"limit": 101})).status_code == 422

    # CSRF on every unsafe method.
    assert (await client.post(f"/api/topics/{debt}/flashcards", json=body)).status_code == 403
    assert (await client.post(f"/api/topics/{debt}/flashcards:generate")).status_code == 403
    assert (await client.post(f"{path}/review", json={"rating": 3})).status_code == 403
    assert (await client.patch(path, json={"suspended": True})).status_code == 403
    assert (await client.delete(path)).status_code == 403

    async with new_client() as anonymous:
        assert (await anonymous.get("/api/flashcards/due")).status_code == 401
    async with new_client() as other:
        token = {"x-csrf-token": await sign_in_other(other, fake_google)}
        topic = f"/api/topics/{debt}/flashcards"
        assert (await other.get(topic)).status_code == 404
        assert (await other.post(topic, json=body, headers=token)).status_code == 404
        assert (await other.post(f"{topic}:generate", headers=token)).status_code == 404
        r = await other.post(f"{path}/review", json={"rating": 3}, headers=token)
        assert r.status_code == 404
        assert r.headers["content-type"] == "application/problem+json"
        assert (await other.patch(path, json={"suspended": True}, headers=token)).status_code == 404
        assert (await other.delete(path, headers=token)).status_code == 404
        r = await other.get("/api/flashcards/due", params={"course_id": str(course)})
        assert r.status_code == 404
        assert (await other.get("/api/flashcards/due")).json()["due_count"] == 0

    assert (await client.delete(path, headers=csrf)).status_code == 204
    assert (await client.patch(path, json={"suspended": True}, headers=csrf)).status_code == 404

    # An archived course's cards leave the queue and can no longer be reviewed.
    kept = await add(client, csrf, debt, "Kept")
    assert (await client.delete(f"/api/courses/{course}", headers=csrf)).status_code == 204
    assert (await client.get("/api/flashcards/due")).json()["due_count"] == 0
    r = await client.post(f"/api/flashcards/{kept}/review", json={"rating": 3}, headers=csrf)
    assert r.status_code == 404
