"""Courses value objects and API models."""

from datetime import date
from decimal import Decimal

from pydantic import BaseModel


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
