"""Reading the log back (EVENTS.md 6): a user's events in global_seq order, upcast to the latest
payload versions, for projections to replay."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.events.envelope import EventEnvelope
from studypilot.events.models import EventRow
from studypilot.events.registry import registry


def envelope(row: EventRow) -> EventEnvelope:
    """A stored event as handlers see it, upcast to the latest payload version."""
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


async def history(db: AsyncSession, user_id: UUID, types: Collection[str]) -> list[EventEnvelope]:
    """The user's events of these types, oldest first."""
    # ponytail: loads the whole history at once; stream it if a user's log outgrows memory.
    rows = await db.scalars(
        select(EventRow)
        .where(EventRow.user_id == user_id, EventRow.type.in_(types))
        .order_by(EventRow.global_seq)
    )
    return [envelope(row) for row in rows]
