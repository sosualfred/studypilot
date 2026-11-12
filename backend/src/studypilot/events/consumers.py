"""Consumers: the registry, queues and the route_event workflow (EVENTS.md 4 to 6).

@consumer("CaptureReceived", name="capture.extract_deadlines", queue="llm")
@DBOS.workflow()
async def extract_deadlines(event_id: str) -> None:
    event = await load_event(event_id)
    ...
"""

from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from dbos import DBOS, SetEnqueueOptions, SetWorkflowID

from studypilot.core.db import transaction
from studypilot.events.envelope import EventEnvelope
from studypilot.events.models import EventRow
from studypilot.events.registry import registry

type ConsumerFn = Callable[[str], Coroutine[Any, Any, None]]


@dataclass(frozen=True)
class QueueSpec:
    worker_concurrency: int
    partitioned: bool = False  # by user_id, one workflow per partition at a time
    polling_interval_sec: float = 1.0


DISPATCH_QUEUE = "dispatch"
QUEUES = {
    # ponytail: route_event runs one at a time per user so ordered consumers see events in
    # global_seq order. At 0.2 s polling that is about 5 routes per second per user; route
    # ordered consumers straight from the dispatcher if that ever becomes the bottleneck.
    DISPATCH_QUEUE: QueueSpec(8, partitioned=True, polling_interval_sec=0.2),
    "default": QueueSpec(8),
    "llm": QueueSpec(3),  # protects provider rate limits and the budget
    "ingest": QueueSpec(1),  # Docling is heavy
    "calendar": QueueSpec(8, partitioned=True),
    "projections": QueueSpec(8, partitioned=True),
}
MAX_PRIORITY = 2**31 - 1  # DBOS priorities are 1..2^31-1; lower runs first


@dataclass(frozen=True)
class Consumer:
    event_type: str
    name: str
    queue: str
    ordered: bool
    fn: ConsumerFn


_by_type: dict[str, list[Consumer]] = {}
_names: set[tuple[str, str]] = set()  # (event type, consumer); IDs are {event_id}:{consumer}


def consumer[F: ConsumerFn](
    event_type: str, *, name: str, queue: str = "default", ordered: bool = False
) -> Callable[[F], F]:
    """Subscribe a DBOS workflow `fn(event_id)` to an event type; apply above @DBOS.workflow()."""

    def register(fn: F) -> F:
        if not registry.is_known(event_type):
            raise ValueError(f"{name}: unknown event type {event_type!r}")
        if (event_type, name) in _names:
            raise ValueError(f"{name!r} already consumes {event_type}")
        if queue not in QUEUES:
            raise ValueError(f"{name}: unknown queue {queue!r}")
        if ordered != QUEUES[queue].partitioned:
            raise ValueError(f"{name}: ordered consumers use a partitioned queue, and only they do")
        _names.add((event_type, name))
        _by_type.setdefault(event_type, []).append(Consumer(event_type, name, queue, ordered, fn))
        return fn

    return register


def subscribers(event_type: str) -> list[Consumer]:
    return list(_by_type.get(event_type, ()))


def partition_key(user_id: UUID | None) -> str:
    return str(user_id) if user_id else "system"


def priority(global_seq: int) -> int:
    return min(max(global_seq, 1), MAX_PRIORITY)


@DBOS.workflow()
async def route_event(event_id: str, event_type: str, partition: str, global_seq: int) -> None:
    """Enqueue one child workflow `{event_id}:{consumer}` per subscriber."""
    for c in subscribers(event_type):
        # Partition and priority keep ordered consumers in global_seq order per user.
        options = (
            SetEnqueueOptions(queue_partition_key=partition, priority=priority(global_seq))
            if c.ordered
            else SetEnqueueOptions()
        )
        with SetWorkflowID(f"{event_id}:{c.name}"), options:
            await DBOS.enqueue_workflow_async(c.queue, c.fn, event_id)


@DBOS.step(retries_allowed=True, max_attempts=5)
async def load_event(event_id: str) -> EventEnvelope:
    """Load an event for a consumer, upcast to the latest payload version."""
    async with transaction() as session:
        row = await session.get(EventRow, UUID(event_id))
    if row is None:
        raise LookupError(f"event {event_id} not found")
    version, payload = registry.load(row.type, row.schema_version, row.payload)
    return EventEnvelope(
        event_id=row.event_id,
        global_seq=row.global_seq,
        type=row.type,
        schema_version=version,
        user_id=row.user_id,
        aggregate_type=row.aggregate_type,
        aggregate_id=row.aggregate_id,
        occurred_at=row.occurred_at,
        causation_id=row.causation_id,
        correlation_id=row.correlation_id,
        actor=row.actor,
        payload=payload,
    )


async def register_queues() -> None:
    """Call after DBOS.launch()."""
    for name, q in QUEUES.items():
        await DBOS.register_queue_async(
            name,
            worker_concurrency=q.worker_concurrency,
            partition_concurrency=1 if q.partitioned else None,
            polling_interval_sec=q.polling_interval_sec,
        )
