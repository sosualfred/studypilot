"""Transactional outbox: the event is written in the state change's transaction (EVENTS.md 3)."""

import json
from contextvars import ContextVar
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.core.ids import new_id
from studypilot.core.time import utc_now
from studypilot.events.envelope import Actor, EventEnvelope
from studypilot.events.models import EventRow
from studypilot.events.registry import registry

CHANNEL = "sp_events"
# Set per request (API middleware); events from one user action share it.
correlation_id: ContextVar[UUID | None] = ContextVar("correlation_id", default=None)


def new_event(
    payload: BaseModel,
    *,
    aggregate_id: UUID,
    user_id: UUID | None,
    actor: Actor = Actor.user,
    causation: EventEnvelope | None = None,
) -> EventEnvelope:
    """Build an envelope. Type, version and aggregate type come from the registered payload class;
    a follow-up event passes the event that caused it and inherits its correlation ID."""
    spec = registry.spec_for(type(payload))
    return EventEnvelope(
        event_id=new_id(),
        type=spec.event_type,
        schema_version=spec.version,
        user_id=user_id,
        aggregate_type=spec.aggregate_type,
        aggregate_id=aggregate_id,
        occurred_at=utc_now(),
        causation_id=causation.event_id if causation else None,
        correlation_id=causation.correlation_id
        if causation
        else (correlation_id.get() or new_id()),
        actor=actor,
        payload=payload,
    )


async def emit(session: AsyncSession, event: EventEnvelope) -> None:
    """Insert the event and NOTIFY. Postgres delivers the notification only on commit."""
    payload = registry.validate(event.type, event.schema_version, event.payload)
    row = EventRow(
        event_id=event.event_id,
        type=event.type,
        schema_version=event.schema_version,
        user_id=event.user_id,
        aggregate_type=event.aggregate_type,
        aggregate_id=event.aggregate_id,
        occurred_at=event.occurred_at,
        causation_id=event.causation_id,
        correlation_id=event.correlation_id,
        actor=event.actor,
        payload=payload,
    )
    session.add(row)
    await session.flush()  # assigns global_seq, the SSE message id
    notice = {  # IDs and type only; stays far below NOTIFY's 8000-byte limit
        "event_id": str(event.event_id),
        "global_seq": row.global_seq,
        "type": event.type,
        "user_id": str(event.user_id) if event.user_id else None,
        "aggregate_type": event.aggregate_type,
        "aggregate_id": str(event.aggregate_id),
        "course_id": payload.get("course_id"),
    }
    await session.execute(
        text("SELECT pg_notify(:channel, :notice)"),
        {"channel": CHANNEL, "notice": json.dumps(notice)},
    )
