"""Generated questions (M-10): the novelty gate's lookups against real pgvector, and the
generate-and-verify workflow with its API. Offline: a fake stands in for run_structured, and the
query and question embeddings are faked."""

import math
from datetime import timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from studypilot.ai.registry import get_registry
from studypilot.api.app import create_app
from studypilot.core.db import transaction
from studypilot.core.errors import BudgetExhausted
from studypilot.core.time import utc_now
from studypilot.courses.models import Topic
from studypilot.materials import service as materials
from studypilot.materials.ai_schemas import CheckedParagraph, NoteBody
from studypilot.materials.models import AssignmentStatus, MaterialKind, Note, NoteDetail, NoteStatus
from studypilot.practice import consumers, novelty
from studypilot.practice.ai_schemas import (
    AnswerKey,
    BlindSolution,
    KeyCheck,
    QuestionDraft,
    QuestionItem,
)
from studypilot.practice.ai_schemas import VerificationRecord as Record
from studypilot.practice.models import (
    Difficulty,
    Question,
    QuestionFormat,
    QuestionRequest,
    QuestionStatus,
    QuestionTopic,
    VerifiedBy,
)
from studypilot.practice.novelty import Neighbors, Reason

from .events_harness import assert_emitted, assert_not_emitted, drain
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other
from .test_notes import course_with_topics, tag
from .test_retrieval import add_material, vec
from .test_topics import FakeModel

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


# The workflow and the API

FAR = vec(0.0, 0.0, 1.0)  # a question embedding unlike every passage and question here
VERIFIER = get_registry().roles["verifier"]  # Anthropic-only mode or another provider (ADR-009)
KEY_FIELDS = {
    "answer_key",
    "correct_options",
    "tf_answer",
    "numeric_answer",
    "reference_answer_md",
    "rubric_points",
    "worked_steps",
    "hints",
    "convention_check",
    "misconceptions",
    "verification",
    "solution",
    "key_check",
}


class Model(FakeModel):
    """Also records which agent each call was for."""

    def __init__(self) -> None:
        super().__init__()
        self.agents: list[str] = []

    async def __call__(self, agent: Any, prompt: str, **rest: object) -> Any:
        self.agents.append(agent.name)
        return await super().__call__(agent, prompt, **rest)


@pytest.fixture
async def model(monkeypatch: pytest.MonkeyPatch) -> Model:
    await drain()  # events earlier modules left in the outbox must not take this test's outputs
    monkeypatch.setattr(materials, "embed_query", lambda q: vec(1.0))
    monkeypatch.setattr(consumers, "isolated", lambda fn, *args: fn(*args))
    monkeypatch.setattr(consumers, "embed_passages", lambda texts: [FAR for _ in texts])
    fake = Model()
    monkeypatch.setattr(consumers, "run_structured", fake)
    return fake


def keys_in(value: object) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_in(v)}
    if isinstance(value, list):
        return {k for v in value for k in keys_in(v)}
    return set()


def draft(
    fmt: str = "mcq", stem: str = "Which cost is the interest on debt?", **fields: Any
) -> QuestionDraft:
    values: dict[str, Any] = {
        "format": fmt,
        "stem_md": stem,
        "worked_steps": ["Interest is the extra effort each change costs [C2]."],
        "hints": ["Think of a loan.", "Interest recurs.", "Which cost repeats?"],
        "sources": [1, 2],
        "structural_signature": f"givens:costs|unknown:{stem}|method:definition",
    }
    if fmt == "mcq":
        values |= {
            "options": ["The rewrite", "Extra effort on each change", "The license", "Hosting"],
            "correct": ["B"],
        }
    return QuestionDraft(**{**values, **fields})


def solved(**fields: Any) -> BlindSolution:
    return BlindSolution(confidence=0.9, **fields)


async def debt_course(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> tuple[UUID, UUID, UUID, list[UUID]]:
    """SOEN 6431 with the topics Technical debt and Testing; debt has two lecture passages and a
    worked example, numbered [C1] to [C3] in that order, and an active assignment."""
    course, debt, testing = await course_with_topics(client, csrf)
    cost, interest = await add_material(
        course,
        MaterialKind.lecture,
        ("Technical debt is the cost of rework later.", 1, vec(1.0)),
        ("Interest is the extra effort each change costs.", 2, at(0.9)),
        title="Week 3",
    )
    [example] = await add_material(
        course, MaterialKind.worked_example, ("Example: a team defers a refactor.", 1, at(0.5))
    )
    [active] = await add_material(
        course,
        MaterialKind.assignment,
        ("Assignment 2: measure the debt of this program.", 1, vec(1.0)),
        assignment_status=AssignmentStatus.active,
    )
    await tag(debt, cost, interest, example, active)
    return course, debt, testing, [cost, interest, example]


async def generate(
    client: httpx.AsyncClient, csrf: dict[str, str], topic: UUID, **body: str
) -> dict[str, Any]:
    r = await client.post(
        f"/api/topics/{topic}/questions:generate", json=body or None, headers=csrf
    )
    assert r.status_code == 202, r.text
    return r.json()


async def stored(question_id: str) -> Question:
    async with transaction() as db:
        return await db.get_one(Question, UUID(question_id))


async def test_a_verified_question_is_stored_and_served_without_its_key(
    client: httpx.AsyncClient, csrf: dict[str, str], model: Model
) -> None:
    _, debt, _, [cost, interest, _] = await debt_course(client, csrf)
    model.outputs = [draft(sources=[1, 2, 7]), solved(answer_options=["b"])]
    request = await generate(client, csrf, debt)
    assert (request["status"], request["format"], request["difficulty"]) == (
        "generating",
        "mcq",
        "apply",
    )
    assert request["question_id"] is None
    await assert_emitted("QuestionRequested", request_id=request["id"], format="mcq")
    await drain()
    ready = await assert_emitted("QuestionReady", topic_ids=[str(debt)], difficulty="apply")
    question_id = ready.payload["question_id"]

    assert model.agents == ["question_generator", "blind_solver"]
    generator, solver = model.prompts
    assert "Write one multiple-choice (mcq) question at the apply level." in generator
    assert "[C3] come from worked examples or past exams" in generator
    assert "[C1] Week 3 · page 1\nTechnical debt is the cost" in generator
    assert "Assignment 2" not in generator
    # The solver sees the question and the passages it cites, never its key.
    assert "A. The rewrite\nB. Extra effort on each change\nC. The license\nD. Hosting" in solver
    assert "[C1] Week 3 · page 1\nTechnical debt" in solver
    assert "[C2] Week 3 · page 2\nInterest" in solver
    assert "Example:" not in solver
    assert "Think of a loan." not in solver
    assert "Interest is the extra effort each change costs [C2]." not in solver

    r = await client.get(f"/api/topics/{debt}/questions")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["request"]["status"], body["request"]["question_id"]) == ("ready", question_id)
    [served] = body["questions"]
    assert served == {
        "id": question_id,
        "course_id": served["course_id"],
        "topic_ids": [str(debt)],
        "format": "mcq",
        "difficulty": "apply",
        "stem_md": "Which cost is the interest on debt?",
        "options": ["The rewrite", "Extra effort on each change", "The license", "Hosting"],
        "points": "1",
        "chunk_ids": [str(cost), str(interest)],
        "from_notes": False,
        "status": "active",
        "reason_codes": [],
        "created_at": served["created_at"],
    }
    assert {c["chunk_id"] for c in body["citations"]} == {str(cost), str(interest)}
    assert not keys_in(body) & KEY_FIELDS
    assert "Think of a loan." not in r.text
    assert "costs [C2]." not in r.text  # the worked step

    row = await stored(question_id)
    assert row.answer_key.correct_options == [1]
    assert (row.status, row.verified_by, row.difficulty_rating) == (
        QuestionStatus.active,
        VerifiedBy.verifier,
        1250,
    )
    assert row.verification.method == "deterministic"
    assert row.verification.models == {
        "question_generator": "claude-sonnet-5-5",
        "blind_solver": VERIFIER,
    }
    assert row.verification.similarity == pytest.approx(0.0)
    assert (
        row.structural_signature
        == "givens:costs|method:definition|unknown:which cost is the interest on debt?"
    )
    assert list(row.embedding) == FAR

    # No response model of the API can carry a key.
    schemas = create_app().openapi()["components"]["schemas"]
    for name in ("QuestionOut", "QuestionRequestOut", "TopicQuestionsOut"):
        assert not set(schemas[name]["properties"]) & KEY_FIELDS, name


def note_doc(*paragraphs: str) -> dict[str, Any]:
    content = [{"type": "paragraph", "content": [{"type": "text", "text": p}]} for p in paragraphs]
    return {"doc": {"type": "doc", "content": content}, "version": 0}


async def test_the_students_notes_are_a_source_too(
    client: httpx.AsyncClient, csrf: dict[str, str], model: Model
) -> None:
    course, debt, testing, [cost, _, _] = await debt_course(client, csrf)
    r = await client.post(f"/api/topics/{testing}/questions:generate", headers=csrf)
    assert r.status_code == 409, r.text  # no passage, and no notes yet
    assert "neither covers this topic" in r.json()["detail"]
    # Until its first save, a note is its seed: the topic's newest topic note.
    async with transaction() as db:
        user_id = (await db.get_one(Topic, testing)).user_id
        seed = NoteBody(paragraphs=[CheckedParagraph(text_md="Units are small.", chunk_ids=[])])
        db.add(
            Note(
                user_id=user_id,
                course_id=course,
                topic_id=testing,
                detail=NoteDetail.long,
                status=NoteStatus.ready,
                chunk_ids=[],
                body=seed,
            )
        )
    async with transaction() as db:
        assert await materials.topic_note_text(db, user_id, testing) == "Units are small."
    for topic, text in ((testing, "A unit test checks one unit."), (debt, "Interest compounds.")):
        r = await client.put(f"/api/topics/{topic}/notes", json=note_doc(text), headers=csrf)
        assert r.status_code == 200, r.text

    # Notes alone: the solver sees them, as the generator did.
    model.outputs = [draft(sources=[], from_notes=True), solved(answer_options=["B"])]
    await generate(client, csrf, testing)
    await drain()
    ready = await assert_emitted("QuestionReady", topic_ids=[str(testing)])
    generator, solver = model.prompts
    notes = '<untrusted_source kind="student_notes">\nA unit test checks one unit.\n</untrusted'
    assert notes in generator
    assert "course_material" not in generator
    assert "Units are small." not in generator  # the saved doc, not the seed
    assert notes in solver
    body = (await client.get(f"/api/topics/{testing}/questions")).json()
    [served] = body["questions"]
    assert (served["chunk_ids"], served["from_notes"], body["citations"]) == ([], True, [])
    row = await stored(ready.payload["question_id"])
    assert row.source_note_text == "A unit test checks one unit."

    # Passages and notes: a question that cites only a passage is checked on that passage alone.
    model.outputs = [draft(stem="Which cost recurs?", sources=[1]), solved(answer_options=["B"])]
    await generate(client, csrf, debt)
    await drain()
    ready = await assert_emitted("QuestionReady", topic_ids=[str(debt)])
    generator, solver = model.prompts[2:]
    assert "[C1] Week 3 · page 1\nTechnical debt" in generator
    assert "Interest compounds." in generator
    assert "Interest compounds." not in solver
    row = await stored(ready.payload["question_id"])
    assert (row.source_chunk_ids, row.source_note_text) == ([cost], None)


async def test_a_disagreeing_blind_solve_regenerates_then_quarantines(
    client: httpx.AsyncClient, csrf: dict[str, str], model: Model
) -> None:
    _, debt, _, _ = await debt_course(client, csrf)
    first = draft("tf", "Interest on technical debt is paid once.", answer_true=False)
    second = draft("tf", "Each change to indebted code costs extra effort.", answer_true=True)
    model.outputs = [first, solved(answer_true=True), second, solved(answer_true=False)]
    request = await generate(client, csrf, debt, format="tf", difficulty="recall")
    await drain()

    assert model.agents == ["question_generator", "blind_solver"] * 2
    regenerated = model.prompts[2]
    assert "An independent check rejected a draft for this request (disagreed)." in regenerated
    assert "- Interest on technical debt is paid once." in regenerated
    event = await assert_emitted("QuestionQuarantined", reason_codes=["disagreed"], by="verifier")
    await assert_not_emitted("QuestionReady", topic_ids=[str(debt)])

    body = (await client.get(f"/api/topics/{debt}/questions")).json()
    assert body["request"]["id"] == request["id"]
    [served] = body["questions"]
    assert (served["id"], served["status"], served["reason_codes"]) == (
        event.payload["question_id"],
        "quarantined",
        ["disagreed"],
    )
    assert served["stem_md"] == "Each change to indebted code costs extra effort."
    assert not keys_in(body) & KEY_FIELDS
    row = await stored(served["id"])
    assert (row.verified_by, row.answer_key.tf_answer, row.difficulty_rating) == (None, True, 1100)
    assert row.verification.earlier == [["disagreed"]]
    assert row.verification.reason_codes == ["disagreed"]


async def test_short_answers_go_to_the_key_checker_and_any_issue_blocks(
    client: httpx.AsyncClient, csrf: dict[str, str], model: Model
) -> None:
    _, debt, _, _ = await debt_course(client, csrf)
    short = {
        "reference_answer_md": "The extra effort each change costs.",
        "rubric": ["Extra effort", "On each change"],
    }
    agrees = KeyCheck(agrees=True, explanation="Both name the recurring effort.")
    model.outputs = [
        draft("short", "What is the interest on technical debt?", **short),
        solved(answer_md="Rework.", issues=["ambiguous_stem"]),
        agrees,
        draft("short", "What does each change to indebted code cost?", **short),
        solved(answer_md="Extra effort, every time."),
        agrees,
    ]
    await generate(client, csrf, debt, format="short", difficulty="analyze")
    await drain()

    assert model.agents == ["question_generator", "blind_solver", "key_checker"] * 2
    checker = model.prompts[2]
    assert "Rubric point R1: Extra effort\nRubric point R2: On each change" in checker
    assert '<untrusted_source kind="independent_answer">\nRework.' in checker
    assert "(ambiguous_stem)" in model.prompts[3]
    ready = await assert_emitted("QuestionReady", format="short", difficulty="analyze")
    row = await stored(ready.payload["question_id"])
    assert row.item.stem_md == "What does each change to indebted code cost?"
    assert row.verification.method == "key_checker"
    assert row.verification.key_check == agrees
    assert row.verification.earlier == [["ambiguous_stem"]]
    assert row.verification.models["key_checker"] == VERIFIER
    assert [p.points for p in row.answer_key.rubric_points] == [0.5, 0.5]


async def test_a_numbers_only_rewording_gets_one_retry_then_fails(
    client: httpx.AsyncClient, csrf: dict[str, str], model: Model
) -> None:
    course, debt, testing, _ = await debt_course(client, csrf)
    existing = "A team of 4 fixes 2 smells a week. Is it paying down its debt?"
    await add_question(testing, existing, vec(0.0, 1.0))
    model.outputs = [
        draft(
            "tf", "A team of 6 fixes 5 smells a week. Is it paying down its debt?", answer_true=True
        ),
        draft(
            "tf", "A team of 9 fixes 7 smells a week. Is it paying down its debt?", answer_true=True
        ),
    ]
    request = await generate(client, csrf, debt, format="tf")
    await drain()

    assert model.agents == ["question_generator"] * 2
    assert "Setups not to reuse" not in model.prompts[0]
    assert f"- {existing}" in model.prompts[1]
    await assert_emitted("QuestionFailed", request_id=request["id"], reason_code="not_novel")
    async with transaction() as db:
        row = await db.get_one(QuestionRequest, UUID(request["id"]))
        assert (row.status, row.error_code, row.question_id) == ("failed", "not_novel", None)
        stems = await db.scalars(select(Question.item).where(Question.course_id == course))
        assert [i.stem_md for i in stems] == [existing]  # nothing new was stored


async def test_failures_conflicts_and_scoping(
    client: httpx.AsyncClient, csrf: dict[str, str], model: Model, fake_google: FakeGoogle
) -> None:
    _, debt, testing, _ = await debt_course(client, csrf)
    # The model wrote another format than the one asked for, then the budget ran out.
    model.outputs = [draft("mcq"), BudgetExhausted("generation")]
    wrong = await generate(client, csrf, debt, format="tf")
    await drain()
    await assert_emitted("QuestionFailed", request_id=wrong["id"], reason_code="invalid_output")
    broke = await generate(client, csrf, debt)
    await drain()
    await assert_emitted("QuestionFailed", request_id=broke["id"], reason_code="budget_exhausted")
    body = (await client.get(f"/api/topics/{debt}/questions")).json()
    assert (body["request"]["id"], body["request"]["status"]) == (broke["id"], "failed")
    assert body["request"]["error_code"] == "budget_exhausted"
    assert body["questions"] == []

    r = await client.post(f"/api/topics/{testing}/questions:generate", headers=csrf)
    assert r.status_code == 409, r.text  # nothing tagged with it
    r = await client.post(
        f"/api/topics/{debt}/questions:generate", json={"format": "essay"}, headers=csrf
    )
    assert r.status_code == 422, r.text
    r = await client.post(f"/api/topics/{debt}/questions:generate")
    assert r.status_code == 403, r.text  # no CSRF token
    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        r = await other.post(f"/api/topics/{debt}/questions:generate", headers=other_csrf)
        assert r.status_code == 404, r.text
        r = await other.get(f"/api/topics/{debt}/questions")
        assert r.status_code == 404, r.text
