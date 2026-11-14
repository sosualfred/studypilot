"""Practice event payloads (EVENTS.md 9)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from studypilot.events import event_payload
from studypilot.practice.models import Difficulty, QuestionFormat


@event_payload("QuestionRequested", aggregate="topic")
class QuestionRequested(BaseModel):
    request_id: UUID  # the question_requests row, status generating
    course_id: UUID
    topic_id: UUID
    format: QuestionFormat
    difficulty: Difficulty


@event_payload("QuestionReady", aggregate="question")
class QuestionReady(BaseModel):
    """A question passed the novelty gate and blind verification; it may be served."""

    question_id: UUID
    course_id: UUID
    topic_ids: list[UUID]
    format: QuestionFormat
    difficulty: Difficulty


@event_payload("QuestionQuarantined", aggregate="question")
class QuestionQuarantined(BaseModel):
    """Verification failed on the draft and on its regeneration; never served (PRA-5)."""

    question_id: UUID
    course_id: UUID
    topic_ids: list[UUID]
    reason_codes: list[str]  # disagreed, or the blocking issues found
    by: Literal["verifier", "user"]  # user: from the quarantine review (M-14)


@event_payload("QuestionFailed", aggregate="topic")
class QuestionFailed(BaseModel):
    request_id: UUID
    course_id: UUID
    topic_id: UUID
    # budget_exhausted, model_unavailable, invalid_output, not_novel or error
    reason_code: str
