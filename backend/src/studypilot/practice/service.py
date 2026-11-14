"""Practice reads (API.md 4). Generation is in questions.py."""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.courses import service as courses
from studypilot.materials import service as materials
from studypilot.practice.models import Question, QuestionRequest, QuestionStatus, QuestionTopic
from studypilot.practice.schemas import QuestionOut, QuestionRequestOut, TopicQuestionsOut


def question_out(row: Question, topic_ids: list[UUID]) -> QuestionOut:
    """A question as a student sees it: never its key."""
    quarantined = row.status == QuestionStatus.quarantined
    return QuestionOut(
        id=row.id,
        course_id=row.course_id,
        topic_ids=topic_ids,
        format=row.format,
        difficulty=row.difficulty,
        stem_md=row.item.stem_md,
        options=row.item.options,
        points=row.item.points,
        chunk_ids=row.source_chunk_ids,
        from_notes=row.source_note_text is not None,
        status=row.status,
        reason_codes=row.verification.reason_codes if quarantined else [],
        created_at=row.created_at,
    )


async def topic_questions(db: AsyncSession, user_id: UUID, topic_id: UUID) -> TopicQuestionsOut:
    """The topic's questions, newest first, the newest request for one, and the passages they
    cite. 404 for a topic that is not the user's."""
    await courses.topic_brief(db, user_id, topic_id)
    request = await db.scalar(
        select(QuestionRequest)
        .where(QuestionRequest.user_id == user_id, QuestionRequest.topic_id == topic_id)
        .order_by(QuestionRequest.created_at.desc(), QuestionRequest.id.desc())
        .limit(1)
    )
    rows = list(
        await db.scalars(
            select(Question)
            .join(QuestionTopic, QuestionTopic.question_id == Question.id)
            .where(Question.user_id == user_id, QuestionTopic.topic_id == topic_id)
            .order_by(Question.created_at.desc(), Question.id.desc())
        )
    )
    topics: defaultdict[UUID, list[UUID]] = defaultdict(list)
    links = await db.execute(
        select(QuestionTopic.question_id, QuestionTopic.topic_id).where(
            QuestionTopic.question_id.in_([r.id for r in rows])
        )
    )
    for question_id, linked in links:
        topics[question_id].append(linked)
    cited = {c for r in rows for c in r.source_chunk_ids}
    return TopicQuestionsOut(
        request=QuestionRequestOut.model_validate(request) if request else None,
        questions=[question_out(r, topics[r.id]) for r in rows],
        citations=await materials.citations(db, user_id, cited),
    )
