"""Practice API models (API.md 4): questions as a student sees them, and requests for them. None
of these carries an answer key, hints or a verification record: those reach a client only once
the rules allow (ALGORITHMS.md 10)."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from studypilot.materials.schemas import Citation
from studypilot.practice.ai_schemas import Format
from studypilot.practice.models import Difficulty, QuestionFormat, QuestionStatus, RequestStatus


class QuestionRequestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Format = "mcq"
    difficulty: Difficulty = Difficulty.apply


class QuestionRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    topic_id: UUID
    format: QuestionFormat
    difficulty: Difficulty
    status: RequestStatus
    error_code: str | None  # once failed
    question_id: UUID | None  # once ready
    created_at: datetime


class QuestionOut(BaseModel):
    id: UUID
    course_id: UUID
    topic_ids: list[UUID]
    format: QuestionFormat
    difficulty: Difficulty
    stem_md: str
    options: list[str] | None  # mcq and multi, in order
    points: Decimal
    chunk_ids: list[UUID]  # the passages it cites, listed in `citations`
    from_notes: bool  # it cites the student's notes on its topic (M-27)
    status: QuestionStatus
    reason_codes: list[str]  # why it is quarantined; empty otherwise
    created_at: datetime


class TopicQuestionsOut(BaseModel):
    request: QuestionRequestOut | None  # the newest request
    questions: list[QuestionOut]  # newest first
    citations: list[Citation]  # every passage the questions cite
