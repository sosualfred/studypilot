"""Courses event payloads (EVENTS.md 9)."""

from uuid import UUID

from pydantic import BaseModel

from studypilot.events import event_payload


@event_payload("CourseCreated", aggregate="course")
class CourseCreated(BaseModel):
    course_id: UUID
    code: str
    term: str
