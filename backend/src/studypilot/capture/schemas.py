"""Capture API models (API.md 3.4)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from studypilot.capture.models import CaptureKind, CaptureStatus, EventStatus, EventType
from studypilot.core.refs import SourceRef


class CaptureOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: CaptureStatus
    kind: CaptureKind
    course_id: UUID | None
    material_id: UUID | None  # set when read from a course material (M-21)
    mime: str | None
    size_bytes: int | None
    page_count: int | None
    error_code: str | None
    nothing_found_reason: str | None
    created_at: datetime


class CapturePage(BaseModel):
    items: list[CaptureOut]
    next_cursor: str | None


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: EventStatus
    type: EventType
    title: str
    course_id: UUID | None
    start_at: datetime | None
    end_at: datetime | None
    due_at: datetime | None
    all_day: bool
    timezone: str
    location: str | None
    weight_pct: Decimal | None
    source: SourceRef
    field_confidence: dict[str, float]
    ambiguity: str | None
    possible_duplicate_of: UUID | None
    supersedes_id: UUID | None


class CaptureDetail(CaptureOut):
    candidates: list[CandidateOut]


class AcademicEventOut(CandidateOut):
    capture_id: UUID | None
    version: int
    confirmed_at: datetime | None


Title = Annotated[str, Field(min_length=1, max_length=200)]
Weight = Annotated[
    Decimal,
    Field(ge=0, le=100, max_digits=5, decimal_places=2),
    AfterValidator(lambda v: v.quantize(Decimal("0.01"))),  # "10" and "10.00" read back alike
]


def _zone(value: str | None) -> str | None:
    if value is not None:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("unknown IANA timezone") from None
    return value


Zone = Annotated[str, AfterValidator(_zone)]


class _EventBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: UUID | None = None
    start_at: AwareDatetime | None = None  # times are UTC
    end_at: AwareDatetime | None = None
    due_at: AwareDatetime | None = None
    location: Annotated[str, Field(max_length=200)] | None = None
    weight_pct: Weight | None = None


class EventFields(_EventBody):
    """Edits: omitted fields stay as they are."""

    type: EventType | None = None
    title: Title | None = None
    all_day: bool | None = None
    timezone: Zone | None = None  # the wall-clock zone for display


class AcademicEventIn(_EventBody):
    """Manual entry: confirmed immediately."""

    type: EventType
    title: Title
    all_day: bool = False
    timezone: Zone = "America/Toronto"


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: UUID
    action: Literal["confirm", "reject", "merge"]
    fields: EventFields | None = None  # edits made in review, applied before confirm or merge
    target_event_id: UUID | None = None  # merge only

    @model_validator(mode="after")
    def _merge_target(self) -> Self:
        if (self.action == "merge") != (self.target_event_id is not None):
            raise ValueError("target_event_id is required for merge, and only for merge")
        return self


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[Decision] = Field(min_length=1, max_length=100)


class Merged(BaseModel):
    candidate_id: UUID
    target_event_id: UUID


class ConfirmOut(BaseModel):
    confirmed: list[UUID]
    rejected: list[UUID]
    merged: list[Merged]


class OverviewEvent(BaseModel):
    id: UUID
    type: EventType
    title: str
    when: datetime  # due_at, else start_at
    all_day: bool
    weight_pct: Decimal | None


class OverviewCourse(BaseModel):
    course_id: UUID | None  # None groups events without a course
    code: str | None
    weight_pct: Decimal  # total stated weight
    events: list[OverviewEvent]


class OverviewWeek(BaseModel):
    number: int  # 1 is the week the term starts in
    starts_on: date  # a Monday
    courses: list[OverviewCourse]


class SemesterOverview(BaseModel):
    term: str
    starts_on: date
    ends_on: date
    timezone: str
    weeks: list[OverviewWeek]
    courses: list[OverviewCourse]  # term totals per course
