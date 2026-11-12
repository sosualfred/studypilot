"""Outbox dispatcher: LISTEN plus a 2-second poll. Each event starts route_event once (EVENTS.md 4).

Rows are selected by `dispatched_at IS NULL`, never by a global_seq high-water mark: identities
are assigned at insert, so transactions can commit out of order.
"""

import asyncio
from typing import Any, cast

import asyncpg  # pyright: ignore[reportMissingTypeStubs]
import structlog
from dbos import DBOS, SetEnqueueOptions, SetWorkflowID
from sqlalchemy import func, select, update
from sqlalchemy.engine import make_url

from studypilot.core.config import get_settings
from studypilot.core.db import transaction
from studypilot.events.consumers import DISPATCH_QUEUE, partition_key, priority, route_event
from studypilot.events.models import EventRow
from studypilot.events.outbox import CHANNEL

log = structlog.get_logger("studypilot.events")

BATCH_SIZE = 100
POLL_SECONDS = 2.0


async def dispatch_once() -> int:
    """Claim up to BATCH_SIZE undispatched events and start route_event for each.

    The workflow ID is the event ID, so a crash before the commit only causes a no-op restart.
    """
    async with transaction() as session:
        rows = (
            await session.execute(
                select(EventRow.event_id, EventRow.type, EventRow.user_id, EventRow.global_seq)
                .where(EventRow.dispatched_at.is_(None))
                .order_by(EventRow.global_seq)
                .limit(BATCH_SIZE)
                .with_for_update(skip_locked=True)
            )
        ).all()
        for event_id, event_type, user_id, seq in rows:
            key = partition_key(user_id)
            with (
                SetWorkflowID(str(event_id)),
                SetEnqueueOptions(queue_partition_key=key, priority=priority(seq)),
            ):
                await DBOS.enqueue_workflow_async(
                    DISPATCH_QUEUE, route_event, str(event_id), event_type, key, seq
                )
        if rows:
            await session.execute(
                update(EventRow)
                .where(EventRow.event_id.in_([r.event_id for r in rows]))
                .values(dispatched_at=func.now())
            )
    return len(rows)


async def run_dispatcher(stop: asyncio.Event) -> None:
    wake = asyncio.Event()
    listener: Any = None  # asyncpg ships without complete type hints
    dsn = make_url(get_settings().database_url).set(drivername="postgresql")
    while not stop.is_set():
        wake.clear()  # before dispatching, so a NOTIFY during the batch is not lost
        try:
            if listener is None or listener.is_closed():
                pg = cast(Any, asyncpg)
                listener = await pg.connect(dsn.render_as_string(hide_password=False))
                await listener.add_listener(CHANNEL, lambda *_: wake.set())  # pyright: ignore[reportUnknownLambdaType]
            while await dispatch_once() == BATCH_SIZE:
                pass
        except Exception:
            log.exception("dispatch_failed")  # the next poll retries
        waiters = [asyncio.ensure_future(wake.wait()), asyncio.ensure_future(stop.wait())]
        await asyncio.wait(waiters, timeout=POLL_SECONDS, return_when=asyncio.FIRST_COMPLETED)
        for w in waiters:
            w.cancel()
    if listener is not None:
        await listener.close()
