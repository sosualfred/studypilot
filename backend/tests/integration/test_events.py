"""Outbox, dispatcher and consumers on real Postgres with DBOS in-process (EVENTS.md 10)."""

import asyncio
from typing import Any
from uuid import UUID

import pytest
from dbos import DBOS
from pydantic import BaseModel
from sqlalchemy import update

from studypilot.auth.models import User
from studypilot.core.db import transaction
from studypilot.core.ids import new_id
from studypilot.core.time import utc_now
from studypilot.events.consumers import consumer, load_event
from studypilot.events.envelope import Actor
from studypilot.events.models import EventRow
from studypilot.events.outbox import emit, new_event
from studypilot.events.registry import event_payload, upcaster

from .events_harness import assert_emitted, assert_not_emitted, drain

pytestmark = pytest.mark.usefixtures("dbos_worker")


@event_payload("HarnessPinged", aggregate="harness", version=1)
class PingedV1(BaseModel):
    n: int


@event_payload("HarnessPinged", aggregate="harness", version=2)
class Pinged(BaseModel):
    n: int
    note: str  # each test uses its own note, so tests sharing the events table stay apart


@upcaster("HarnessPinged", from_version=1)
def _pinged_v1_to_v2(payload: dict[str, Any]) -> dict[str, Any]:
    return {**payload, "note": "upcast"}


runs: list[tuple[str, str, int]] = []  # (consumer, note, n)


@consumer("HarnessPinged", name="harness.plain")
@DBOS.workflow()
async def plain(event_id: str) -> None:
    p = (await load_event(event_id)).payload_as(Pinged)
    runs.append(("plain", p.note, p.n))


@consumer("HarnessPinged", name="harness.ordered", queue="projections", ordered=True)
@DBOS.workflow()
async def ordered(event_id: str) -> None:
    p = (await load_event(event_id)).payload_as(Pinged)
    await asyncio.sleep(0.05 / p.n)  # earlier events finish last unless the queue serializes them
    runs.append(("ordered", p.note, p.n))


def ran(note: str) -> list[tuple[str, int]]:
    return [(c, n) for c, note_, n in runs if note_ == note]


@pytest.fixture
async def user() -> UUID:
    async with transaction() as session:
        u = User(email=f"{new_id().hex}@example.test")
        session.add(u)
    return u.id


async def emit_pinged(user: UUID, n: int, note: str) -> UUID:
    async with transaction() as session:
        event = new_event(Pinged(n=n, note=note), aggregate_id=new_id(), user_id=user)
        await emit(session, event)
    return event.event_id


async def test_rolled_back_transaction_emits_nothing(user: UUID) -> None:
    note = new_id().hex

    async def emit_then_fail() -> None:
        async with transaction() as session:
            await emit(
                session, new_event(Pinged(n=1, note=note), aggregate_id=new_id(), user_id=user)
            )
            raise RuntimeError("rolled back")

    with pytest.raises(RuntimeError, match="rolled back"):
        await emit_then_fail()
    await drain()
    await assert_not_emitted("HarnessPinged", note=note)
    assert ran(note) == []


async def test_dispatching_twice_runs_each_consumer_once(user: UUID) -> None:
    note = new_id().hex
    event_id = await emit_pinged(user, 1, note)
    await drain()
    async with transaction() as session:  # as if the dispatcher crashed before marking the row
        await session.execute(
            update(EventRow).where(EventRow.event_id == event_id).values(dispatched_at=None)
        )
    await drain()
    assert sorted(ran(note)) == [("ordered", 1), ("plain", 1)]
    assert (await assert_emitted("HarnessPinged", note=note)).dispatched_at is not None


async def test_ordered_consumer_keeps_per_user_order(user: UUID) -> None:
    note = new_id().hex
    for n in (1, 2, 3):
        await emit_pinged(user, n, note)
    await drain()
    assert [n for c, n in ran(note) if c == "ordered"] == [1, 2, 3]


async def test_consumers_get_old_rows_upcast(user: UUID) -> None:
    async with transaction() as session:  # a row written before v2 existed
        session.add(
            EventRow(
                event_id=new_id(),
                type="HarnessPinged",
                schema_version=1,
                user_id=user,
                aggregate_type="harness",
                aggregate_id=new_id(),
                occurred_at=utc_now(),
                correlation_id=new_id(),
                actor=Actor.system,
                payload={"n": 7},
            )
        )
    await drain()
    assert sorted(ran("upcast")) == [("ordered", 7), ("plain", 7)]
