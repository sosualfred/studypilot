"""Courses value objects and API models."""

from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from studypilot.capture.schemas import AcademicEventIn, EventType
from studypilot.core.refs import SourceRef


class AiPolicy(StrEnum):
    allowed = "allowed"
    limited = "limited"
    prohibited = "prohibited"
    unknown = "unknown"


class RoundingRule(StrEnum):
    none = "none"
    nearest_int = "nearest_int"
    half_up_1dp = "half_up_1dp"


class ComponentKind(StrEnum):
    assignment = "assignment"
    quiz = "quiz"
    lab = "lab"
    midterm = "midterm"
    final = "final"
    project = "project"
    participation = "participation"
    presentation = "presentation"
    other = "other"


class ResultSource(StrEnum):
    manual = "manual"
    graded_exam = "graded_exam"
    import_ = "import"


class OutlineStatus(StrEnum):
    received = "received"
    extracting = "extracting"
    extracted = "extracted"
    failed = "failed"
    confirmed = "confirmed"
    rejected = "rejected"


class TopicSource(StrEnum):
    outline = "outline"
    headings = "headings"
    manual = "manual"


class NeedStatus(StrEnum):
    secured = "secured"
    reachable = "reachable"
    not_reachable = "not_reachable"


class Assumption(StrEnum):
    """How the other remaining work is assumed to go (ALGORITHMS.md 2)."""

    current = "current"  # each component's average, or the course average when ungraded
    perfect = "perfect"
    custom = "custom"  # assume_pct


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


# Grading schemes, results and projections (API.md 4.1)
Name = Annotated[str, Field(min_length=1, max_length=100)]
# Quantized to the column scale, so a value reads back the way it was saved ("30" -> "30.00").
Pct = Annotated[
    Decimal,
    Field(ge=0, le=100, max_digits=5, decimal_places=2),
    AfterValidator(lambda v: v.quantize(Decimal("0.01"))),
]
Score = Annotated[
    Decimal,
    Field(ge=0, max_digits=8, decimal_places=3),
    AfterValidator(lambda v: v.quantize(Decimal("0.001"))),
]
MaxScore = Annotated[
    Decimal,
    Field(gt=0, max_digits=8, decimal_places=3),
    AfterValidator(lambda v: v.quantize(Decimal("0.001"))),
]
ItemIndex = Annotated[int, Field(ge=1, le=100)]
Label = Annotated[str, Field(min_length=1, max_length=100)]


class ComponentIn(BaseModel):
    """A component to keep (send its `id`) or to add (no `id`)."""

    model_config = ConfigDict(extra="forbid")

    id: UUID | None = None
    name: Name
    kind: ComponentKind
    weight_pct: Pct
    item_count: ItemIndex = 1
    drop_lowest: Annotated[int, Field(ge=0, le=99)] = 0
    is_bonus: bool = False
    notes: Annotated[str, Field(max_length=1000)] | None = None


class GradingSchemeIn(BaseModel):
    """The whole scheme in display order. A component left out is removed."""

    model_config = ConfigDict(extra="forbid")

    components: Annotated[list[ComponentIn], Field(max_length=50)]


class ComponentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    kind: ComponentKind
    weight_pct: Decimal
    item_count: int
    drop_lowest: int
    is_bonus: bool
    notes: str | None


class GradingSchemeOut(BaseModel):
    components: list[ComponentOut]


class ResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    component_id: UUID
    item_index: ItemIndex = 1
    item_label: Label | None = None
    score: Score
    max_score: MaxScore


class ResultPatch(BaseModel):
    """Omitted fields stay as they are; null clears `item_label`."""

    model_config = ConfigDict(extra="forbid")

    item_index: ItemIndex | None = None
    item_label: Label | None = None
    score: Score | None = None
    max_score: MaxScore | None = None


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    component_id: UUID
    item_index: int
    item_label: str | None
    score: Decimal
    max_score: Decimal
    source: ResultSource
    recorded_at: datetime


class ComponentStanding(BaseModel):
    component_id: UUID
    name: str
    kind: ComponentKind
    weight_pct: Decimal
    is_bonus: bool
    graded: int  # items with a result
    counted: int  # after drop-lowest
    average_pct: Decimal | None  # of the counted items
    points: Decimal  # locked in: weight x graded fraction x average
    remaining_weight: Decimal


class LetterNeed(BaseModel):
    """The average needed on all remaining work for this letter."""

    letter: str
    min_pct: Decimal
    status: NeedStatus
    needed_pct: Decimal | None  # above 100 when not reachable; null when secured or none left
    formula: str | None


class TargetNeed(BaseModel):
    """The average needed on one component for the target, the rest at the assumed averages."""

    letter: str
    min_pct: Decimal
    component_id: UUID
    assume: Assumption
    assume_pct: Decimal | None
    status: NeedStatus | None  # null: "current" has nothing graded to go on
    needed_pct: Decimal | None
    formula: str | None


class ProjectionOut(BaseModel):
    cutoffs: list[LetterCutoff]  # highest first
    cutoffs_assumed: bool  # the institution default, not the course's own
    rounding_rule: RoundingRule
    components: list[ComponentStanding]
    locked_in: Decimal  # L, without bonus
    bonus: Decimal  # B
    graded_weight: Decimal
    current_average_pct: Decimal | None
    remaining_weight: Decimal
    max_total: Decimal
    projected_total: Decimal | None  # remaining work at the assumed averages
    projected_letter: str | None
    letters: list[LetterNeed]
    target: TargetNeed | None


# Outlines (API.md 4.2). The drafts are both the model's output and what the review form edits.
class ComponentDraft(BaseModel):
    name: str = Field(max_length=100)
    kind: ComponentKind
    weight_pct: Decimal = Field(ge=0, le=100)
    item_count: int = Field(default=1, ge=1, le=100)
    drop_lowest: int = Field(default=0, ge=0, le=99)
    is_bonus: bool = False
    notes: str | None = Field(default=None, max_length=1000)
    source: SourceRef


class TopicDraft(BaseModel):
    name: str = Field(max_length=200)
    week: int | None = Field(default=None, ge=1, le=30)
    description: str | None = Field(default=None, max_length=1000)
    objectives: list[str] = []


class OutlineEventOut(BaseModel):
    """A dated assessment from the outline, in UTC (code converted the model's wall times)."""

    type: EventType
    title: str
    start_at: AwareDatetime | None
    end_at: AwareDatetime | None
    due_at: AwareDatetime | None
    all_day: bool
    timezone: str
    location: str | None
    weight_pct: Decimal | None
    ambiguity: str | None
    source: SourceRef


class OutlineReview(BaseModel):
    course_code: str | None
    course_title: str | None
    term: str | None
    components: list[ComponentDraft]
    events: list[OutlineEventOut]
    topics: list[TopicDraft]
    ai_policy_level: AiPolicy
    ai_policy_text: str | None
    letter_cutoffs: list[LetterCutoff] | None
    allowed_aids: str | None
    warnings: list[str]


class OutlineOut(BaseModel):
    id: UUID
    course_id: UUID
    status: OutlineStatus
    page_count: int
    error: str | None  # a reason code when failed
    created_at: datetime
    review: OutlineReview | None  # once extracted


TopicName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Week = Annotated[int, Field(ge=1, le=30)]
Description = Annotated[str, Field(max_length=1000)]
Objectives = Annotated[
    list[Annotated[str, Field(min_length=1, max_length=500)]], Field(max_length=20)
]


class TopicIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: TopicName
    week: Week | None = None
    description: Description | None = None
    objectives: Objectives = []


class TopicsIn(BaseModel):
    """New topics for a course. `headings` marks ones kept from topic suggestions."""

    model_config = ConfigDict(extra="forbid")

    topics: Annotated[list[TopicIn], Field(min_length=1, max_length=100)]
    source: Literal[TopicSource.manual, TopicSource.headings] = TopicSource.manual


class TopicPatch(BaseModel):
    """Omitted fields stay as they are; null clears `week` or `description`. `objectives`
    replaces the list."""

    model_config = ConfigDict(extra="forbid")

    name: TopicName | None = None
    week: Week | None = None
    description: Description | None = None
    objectives: Objectives | None = None


class TopicOut(BaseModel):
    id: UUID
    course_id: UUID
    name: str
    week: int | None
    description: str | None
    source: TopicSource
    objectives: list[str]


class OutlineConfirmIn(BaseModel):
    """The review as the user left it. Everything is written in one transaction."""

    model_config = ConfigDict(extra="forbid")

    components: Annotated[list[ComponentIn], Field(max_length=50)]
    events: Annotated[list[AcademicEventIn], Field(max_length=100)] = []  # course_id is ignored
    topics: Annotated[list[TopicIn], Field(max_length=100)] = []
    ai_policy: AiPolicy
    ai_policy_text: Annotated[str, Field(max_length=4000)] | None = None
    letter_cutoffs: list[LetterCutoff] | None = None
    allowed_aids: Annotated[str, Field(max_length=1000)] | None = None
