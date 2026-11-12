"""Deadline extraction output (AI.md 6). The model returns local wall times; code converts."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from studypilot.capture.models import EventType
from studypilot.core.refs import SourceRef

CONFIDENCE_KEYS = frozenset({"type", "title", "start", "end", "due", "location", "weight_pct"})


class AcademicEventCandidate(BaseModel):
    type: EventType
    title: str = Field(max_length=200)
    course_hint: str | None = None  # code or name as written in the source
    start_local: datetime | None = None  # naive local wall time
    end_local: datetime | None = None
    due_local: datetime | None = None
    date_only: bool = False
    timezone_text: str | None = None  # as written, e.g. "EST"
    location: str | None = Field(default=None, max_length=200)
    weight_pct: Decimal | None = Field(default=None, ge=0, le=100)
    source: SourceRef
    field_confidence: dict[str, float] = {}
    ambiguity: str | None = Field(default=None, max_length=300)

    @field_validator("start_local", "end_local", "due_local")
    @classmethod
    def _naive(cls, value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=None) if value else None  # never trust a model's offset

    @field_validator("field_confidence")
    @classmethod
    def _known_keys(cls, value: dict[str, float]) -> dict[str, float]:
        return {k: min(max(v, 0.0), 1.0) for k, v in value.items() if k in CONFIDENCE_KEYS}


class DeadlineExtraction(BaseModel):
    candidates: list[AcademicEventCandidate]
    nothing_found_reason: str | None = Field(default=None, max_length=300)
