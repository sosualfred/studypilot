"""Event test harness (EVENTS.md 10): drain the outbox in-process and assert on emitted events."""

import asyncio
from typing import Any

from dbos import DBOS
from pydantic_core import to_jsonable_python
from sqlalchemy import select

from studypilot.core.db import transaction
from studypilot.core.time import utc_now
from studypilot.events.dispatcher import dispatch_once
from studypilot.events.models import EventRow

ACTIVE = ["PENDING", "ENQUEUED", "DELAYED"]
FAILED = ["ERROR", "MAX_RECOVERY_ATTEMPTS_EXCEEDED"]


async def drain() -> None:
    """Dispatch every undispatched event, wait for all resulting workflows, fail on any error.

    Needs the `dbos_worker` fixture. Checks for running workflows before dispatching, so events
    emitted by a consumer that just finished are dispatched too.
    """
    started = utc_now()
    async with asyncio.timeout(30):
        # DBOS has no "all queues idle" event to await, so poll.
        while await DBOS.list_workflows_async(status=ACTIVE, limit=1) or await dispatch_once():  # noqa: ASYNC110
            await asyncio.sleep(0.05)
    failed = await DBOS.list_workflows_async(status=FAILED, start_time=started.isoformat())
    assert not failed, [(w.name, w.workflow_id, w.error) for w in failed]


async def _matching(event_type: str, payload_subset: dict[str, Any]) -> list[EventRow]:
    async with transaction() as session:
        query = (
            select(EventRow)
            .where(EventRow.type == event_type)
            .where(EventRow.payload.contains(to_jsonable_python(payload_subset)))
            .order_by(EventRow.global_seq)
        )
        return list(await session.scalars(query))


async def assert_emitted(event_type: str, **payload_subset: Any) -> EventRow:
    """The latest `event_type` event whose payload contains `payload_subset`."""
    rows = await _matching(event_type, payload_subset)
    assert rows, f"no {event_type} event with payload containing {payload_subset}"
    return rows[-1]


async def assert_not_emitted(event_type: str, **payload_subset: Any) -> None:
    rows = await _matching(event_type, payload_subset)
    assert not rows, f"unexpected {event_type} events: {[r.payload for r in rows]}"
