"""AI event payloads (EVENTS.md 9)."""

from datetime import date

from pydantic import BaseModel

from studypilot.events import event_payload


@event_payload("BudgetThresholdReached", aggregate="budget")
class BudgetThresholdReached(BaseModel):
    month: date
    feature: str  # "_total" for the overall cap
    pct: int


@event_payload("BudgetExhausted", aggregate="budget")
class BudgetExhaustedEvent(BaseModel):  # named apart from core.errors.BudgetExhausted
    month: date
    feature: str
