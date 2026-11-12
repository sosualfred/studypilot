"""Courses value objects and API models."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


class GradeStep(BaseModel):
    letter: str
    gpa: Decimal


class LetterCutoff(BaseModel):
    letter: str
    min_pct: Decimal


class TimeMgmtLink(BaseModel):
    feature: str  # StudyPilot feature, e.g. "weekly_planner"
    resource: str  # the institution's resource name; we link to it, never copy it
    url: str


class TimeMgmtProfile(BaseModel):
    hub_url: str
    links: list[TimeMgmtLink]


class TermInfo(BaseModel):
    key: str  # "2027-winter"
    starts_on: date
    ends_on: date
    exams_from: date | None = None
    exams_to: date | None = None


def _course_code(value: str) -> str:
    """Single spaces and upper case: " soen  6441 " -> "SOEN 6441"."""
    code = " ".join(value.split()).upper()
    if not 2 <= len(code) <= 20:
        raise ValueError("must be 2 to 20 characters")
    return code


CourseCode = Annotated[str, AfterValidator(_course_code)]
Term = Annotated[str, Field(pattern=r"^\d{4}-(winter|summer|fall)$")]
Credits = Annotated[
    Decimal,
    Field(gt=0, le=20, max_digits=3, decimal_places=1),
    AfterValidator(lambda v: v.quantize(Decimal("0.1"))),  # "4" and "4.0" read back alike
]
Title = Annotated[str, Field(min_length=1, max_length=200)]


class CourseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: CourseCode
    term: Term  # "2027-winter"
    title: Title | None = None
    credits: Credits | None = None
    target_letter: str | None = None  # a letter of the institution's scale


class CoursePatch(BaseModel):
    """Omitted fields stay as they are; null clears an optional field."""

    model_config = ConfigDict(extra="forbid")

    code: CourseCode | None = None
    term: Term | None = None
    title: Title | None = None
    credits: Credits | None = None
    target_letter: str | None = None


class CourseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    term: str
    title: str | None
    credits: Decimal | None
    target_letter: str | None
    ai_policy: str
    created_at: datetime
