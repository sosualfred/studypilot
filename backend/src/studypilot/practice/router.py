"""Practice API (API.md 4): generated questions on a topic (M-10)."""

from uuid import UUID

from fastapi import APIRouter

from studypilot.auth.deps import DB, CurrentUser
from studypilot.core import ratelimit
from studypilot.practice import questions, service
from studypilot.practice.models import QuestionFormat
from studypilot.practice.schemas import QuestionRequestIn, QuestionRequestOut, TopicQuestionsOut

router = APIRouter(tags=["practice"])


@router.post("/topics/{topic_id}/questions:generate", status_code=202)
async def generate_question(
    auth: CurrentUser, topic_id: UUID, db: DB, body: QuestionRequestIn | None = None
) -> QuestionRequestOut:
    """Write one question on a topic from the passages of the course's materials tagged with it,
    in `format` (default mcq) at `difficulty` (default apply). Returns the request, `generating`;
    QuestionReady, QuestionQuarantined or QuestionFailed follows. 409 when no indexed material
    covers the topic yet."""
    ratelimit.hit(ratelimit.AI, "ai", str(auth.user.id))
    asked = body or QuestionRequestIn()
    row = await questions.request_question(
        db, auth.user.id, topic_id, QuestionFormat(asked.format), asked.difficulty
    )
    return QuestionRequestOut.model_validate(row)


@router.get("/topics/{topic_id}/questions")
async def get_topic_questions(auth: CurrentUser, topic_id: UUID, db: DB) -> TopicQuestionsOut:
    """The topic's questions without their keys, with the passages they cite, and the newest
    request for one."""
    async with db.begin():
        return await service.topic_questions(db, auth.user.id, topic_id)
