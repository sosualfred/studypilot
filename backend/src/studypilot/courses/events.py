"""Courses event payloads (EVENTS.md 9)."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from studypilot.events import event_payload


@event_payload("CourseCreated", aggregate="course")
class CourseCreated(BaseModel):
    course_id: UUID
    code: str
    term: str


class SchemeComponent(BaseModel):
    id: UUID
    kind: str
    weight_pct: Decimal
    item_count: int
    drop_lowest: int
    is_bonus: bool


@event_payload("GradingSchemeSet", aggregate="course")
class GradingSchemeSet(BaseModel):
    """The whole scheme after a save; it replaces the previous one."""

    course_id: UUID
    components: list[SchemeComponent]


@event_payload("ResultRecorded", aggregate="course")
class ResultRecorded(BaseModel):
    """A new or edited result; consumers keep the latest per result_id."""

    result_id: UUID
    course_id: UUID
    component_id: UUID
    item_index: int
    score: Decimal
    max_score: Decimal


@event_payload("ResultDeleted", aggregate="course")
class ResultDeleted(BaseModel):
    result_id: UUID
    course_id: UUID
    component_id: UUID


@event_payload("OutlineSubmitted", aggregate="outline_extraction")
class OutlineSubmitted(BaseModel):
    extraction_id: UUID
    course_id: UUID


@event_payload("OutlineExtracted", aggregate="outline_extraction")
class OutlineExtracted(BaseModel):
    extraction_id: UUID
    course_id: UUID
    components: int
    events: int
    topics: int


@event_payload("OutlineFailed", aggregate="outline_extraction")
class OutlineFailed(BaseModel):
    extraction_id: UUID
    course_id: UUID
    reason: str  # a reason code, as for CaptureFailed


@event_payload("CourseUpdated", aggregate="course")
class CourseUpdated(BaseModel):
    course_id: UUID
    changed_fields: list[str]


@event_payload("TopicsUpdated", aggregate="course")
class TopicsUpdated(BaseModel):
    course_id: UUID
    added: list[str]
    removed: list[str]
    renamed: list[tuple[str, str]]  # (old, new)


class OutlineEvent(BaseModel):
    """A dated assessment the user confirmed in the outline review, in UTC."""

    type: str
    title: str
    start_at: datetime | None
    end_at: datetime | None
    due_at: datetime | None
    all_day: bool
    timezone: str
    location: str | None
    weight_pct: Decimal | None


@event_payload("OutlineConfirmed", aggregate="outline_extraction")
class OutlineConfirmed(BaseModel):
    """The capture module creates these events, confirmed (capture.create_events_from_outline)."""

    extraction_id: UUID
    course_id: UUID
    events: list[OutlineEvent]
