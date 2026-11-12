"""Auth event payloads (EVENTS.md 9)."""

from typing import Literal

from pydantic import BaseModel

from studypilot.events import event_payload


@event_payload("CalendarConnected", aggregate="oauth_credential")
class CalendarConnected(BaseModel):
    scopes: list[str]


@event_payload("CalendarDisconnected", aggregate="oauth_credential")
class CalendarDisconnected(BaseModel):
    reason: Literal["user", "invalid_grant"]
