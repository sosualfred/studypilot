"""Event envelope (EVENTS.md 2)."""

import builtins
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, SerializeAsAny


class Actor(StrEnum):
    user = "user"
    system = "system"
    extension = "extension"
    ics = "ics"
    calendar = "calendar"


class EventEnvelope(BaseModel):
    event_id: UUID  # UUIDv7
    global_seq: int | None = None  # assigned by the database on insert
    type: str  # "DeadlineConfirmed"
    schema_version: int
    user_id: UUID | None  # None only for system events
    aggregate_type: str  # "academic_event", "attempt", ...
    aggregate_id: UUID
    occurred_at: datetime  # UTC
    causation_id: UUID | None = None  # the event that caused this one
    correlation_id: UUID  # shared by everything from one user action
    actor: Actor
    # Not generic, so envelopes pickle as DBOS step outputs.
    payload: SerializeAsAny[BaseModel]

    def payload_as[M: BaseModel](self, model: builtins.type[M]) -> M:
        payload: BaseModel = self.payload
        if not isinstance(payload, model):
            raise TypeError(f"{self.type} payload is {payload.__class__.__name__}, not {model}")
        return payload
