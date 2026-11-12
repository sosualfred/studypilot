"""Outline extraction output (AI.md 6 and 7.2). The model copies; code checks and converts."""

from pydantic import BaseModel, Field

from studypilot.capture.ai_schemas import AcademicEventCandidate
from studypilot.courses.schemas import AiPolicy, ComponentDraft, LetterCutoff, TopicDraft


class OutlineExtraction(BaseModel):
    course_code: str | None = None
    course_title: str | None = None
    term: str | None = None
    components: list[ComponentDraft]
    events: list[AcademicEventCandidate] = []
    topics: list[TopicDraft] = []
    ai_policy_level: AiPolicy = AiPolicy.unknown
    ai_policy_text: str | None = Field(default=None, max_length=4000)
    letter_cutoffs: list[LetterCutoff] | None = None
    allowed_aids: str | None = Field(default=None, max_length=1000)
    warnings: list[str] = []  # "weights add up to 95", "final weight unclear"
