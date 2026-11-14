"""Generated questions (M-10): the novelty gate's lookups against real pgvector."""

import math
from datetime import timedelta
from uuid import UUID

import httpx
import pytest

from studypilot.core.db import transaction
from studypilot.core.time import utc_now
from studypilot.courses.models import Topic
from studypilot.materials.models import MaterialKind
from studypilot.practice import novelty
from studypilot.practice.ai_schemas import AnswerKey, BlindSolution, QuestionItem
from studypilot.practice.ai_schemas import VerificationRecord as Record
from studypilot.practice.models import (
    Difficulty,
    Question,
    QuestionFormat,
    QuestionStatus,
    QuestionTopic,
)
from studypilot.practice.novelty import Neighbors, Reason

from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other
from .test_notes import course_with_topics
from .test_retrieval import add_material, vec

pytestmark = pytest.mark.usefixtures("dbos_worker")


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


def at(cosine: float) -> list[float]:
    """A vector with this cosine similarity to vec(1.0)."""
    return vec(1.0, math.sqrt(1 / cosine**2 - 1))


async def add_question(
    topic_id: UUID,
    stem: str,
    vector: list[float],
    *,
    signature: str = "givens:a|unknown:b|method:c",
    age: timedelta = timedelta(0),
) -> UUID:
    """A stored question on a topic, as the pipeline saves one."""
    async with transaction() as db:
        topic = await db.get_one(Topic, topic_id)
        solution = BlindSolution(confidence=1)
        row = Question(
            user_id=topic.user_id,
            course_id=topic.course_id,
            format=QuestionFormat.tf,
            difficulty=Difficulty.recall,
            item=QuestionItem(stem_md=stem),
            answer_key=AnswerKey(tf_answer=True, worked_steps=["It says so."], hints=["a"] * 3),
            structural_signature=novelty.signature_key(signature),
            stem_mask_hash=novelty.mask_hash(stem),
            embedding=vector,
            status=QuestionStatus.active,
            verification=Record(solution=solution, method="deterministic", models={}),
            difficulty_rating=1100,
            source_chunk_ids=[],
            created_at=utc_now() - age,
        )
        db.add(row)
        await db.flush()
        link = QuestionTopic(question_id=row.id, topic_id=topic_id, user_id=topic.user_id, weight=1)
        db.add(link)
        return row.id


async def neighbors(
    topic_id: UUID, text: str, vector: list[float], signature: str = "givens:x|unknown:y|method:z"
) -> Neighbors:
    async with transaction() as db:
        topic = await db.get_one(Topic, topic_id)
        return await novelty.neighbors(
            db,
            topic.user_id,
            topic.course_id,
            [topic_id],
            text_hash=novelty.mask_hash(text),
            signature=novelty.signature_key(signature),
            vector=vector,
        )


async def test_the_gate_finds_each_reason_in_the_database(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle
) -> None:
    course, debt, testing = await course_with_topics(client, csrf)
    new = "A system has 3 smells. Which one is technical debt?"
    assert novelty.decide(await neighbors(debt, new, vec(1.0))).passed  # nothing to compare yet

    # Lecture passages do not count; a worked example does, tagged with the topic or not.
    await add_material(course, MaterialKind.lecture, ("The same words exactly.", 1, vec(1.0)))
    assert (await neighbors(debt, new, vec(1.0))).nearest is None
    await add_material(course, MaterialKind.worked_example, ("Example 4: a smell.", 2, at(0.9)))
    found = await neighbors(debt, new, vec(1.0))
    assert found.nearest == ("Example 4: a smell.", pytest.approx(0.9))
    assert novelty.decide(found).reasons == [Reason.too_similar]

    # A recent question on the topic that is nearer still is the one the retry names.
    await add_question(debt, "Which smell is debt?", at(0.95))
    found = await neighbors(debt, new, vec(1.0))
    assert found.nearest == ("Which smell is debt?", pytest.approx(0.95))
    assert novelty.decide(await neighbors(debt, new, at(0.5))).passed  # far from both

    # The same structure on the topic, written differently; not on another topic, nor old.
    far = vec(0.0, 0.0, 1.0)  # unlike every stored vector
    written = "Givens: smells, system | Unknown: debt | Method: inspection"
    same = "givens:system,smells|unknown:debt|method:inspection"
    await add_question(testing, "On testing.", vec(0.0, 1.0), signature=written)
    await add_question(debt, "An old one.", vec(0.0, 1.0), signature=written, age=timedelta(91))
    assert (await neighbors(debt, new, far, same)).same_signature is None
    await add_question(debt, "The same setup.", vec(0.0, 1.0), signature=written)
    found = await neighbors(debt, new, far, same)
    assert found.same_signature == "The same setup."
    assert novelty.decide(found).reasons == [Reason.same_structure]

    # A numbers-only rewording of any question of the user's, on any topic and of any age.
    reworded = "A system has 12 smells. Which one is technical debt?"
    await add_question(testing, reworded, vec(0.0, 1.0), age=timedelta(400))
    result = novelty.decide(await neighbors(debt, new, far))
    assert (result.reasons, result.offending) == ([Reason.numbers_only], reworded)

    # Another user's questions and examples never count.
    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        _, other_debt, _ = await course_with_topics(other, other_csrf)
    assert novelty.decide(await neighbors(other_debt, new, vec(1.0))).passed
