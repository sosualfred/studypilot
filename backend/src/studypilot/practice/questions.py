"""Generated questions (M-10, AI.md 7.5, PRA-1 to PRA-6). question_generator writes a question and
its key from a topic's passages and the student's notes on it (M-27); code checks the draft and
the novelty gate; blind_solver answers it without the key, on another provider; code compares the
answers, or key_checker does for short answers. A disagreement regenerates once, then
quarantines. Retrieval runs in the API process when the user asks, as for notes; the workflow is
in consumers.py."""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.ai.guardrails import plain_dashes
from studypilot.ai.registry import get_registry
from studypilot.auth import service as auth
from studypilot.auth.schemas import StyleSettings
from studypilot.capture.inputs import untrusted
from studypilot.core.db import transaction
from studypilot.core.errors import Conflict, NotFound
from studypilot.courses import service as courses
from studypilot.courses.service import TopicBrief
from studypilot.events import emit, new_event
from studypilot.materials import service as materials
from studypilot.practice import novelty
from studypilot.practice.ai_schemas import (
    LETTERS,
    AnswerKey,
    BlindSolution,
    KeyCheck,
    QuestionDraft,
    QuestionItem,
    RubricPoint,
    VerificationRecord,
    option_index,
)
from studypilot.practice.events import (
    QuestionFailed,
    QuestionQuarantined,
    QuestionReady,
    QuestionRequested,
)
from studypilot.practice.models import (
    Difficulty,
    Question,
    QuestionFormat,
    QuestionRequest,
    QuestionStatus,
    QuestionTopic,
    RequestStatus,
    VerifiedBy,
)
from studypilot.practice.novelty import GateResult

PASSAGES = 12  # as for short notes and cards
POINTS = Decimal(1)
RATING = {Difficulty.recall: 1100, Difficulty.apply: 1250, Difficulty.analyze: 1400}
REL_TOL = Decimal("0.01")  # ALGORITHMS.md 11, with abs_tol 0
# Recorded, not blocking: an easy question is still a correct one. The eval saw verifiers call
# correct recall questions trivial for restating a slide (M-10).
NOT_BLOCKING = {"trivial"}
FORMAT_NAMES = {
    QuestionFormat.mcq: "multiple-choice (mcq)",
    QuestionFormat.multi: "select-all-that-apply (multi)",
    QuestionFormat.tf: "true-or-false (tf)",
    QuestionFormat.short: "short-answer (short)",
    QuestionFormat.math: "math (math)",
}


@dataclass(frozen=True)
class QuestionJob:
    """A request with all its prompts need. A DBOS step output, so a replay builds the same
    prompts."""

    request_id: UUID
    user_id: UUID
    course_id: UUID
    topic_id: UUID
    format: QuestionFormat
    difficulty: Difficulty
    topic: TopicBrief
    style: StyleSettings
    chunk_ids: list[UUID]
    examples: list[int]  # the passages from worked examples and past exams, by number
    passages: str  # numbered, as the prompt shows them
    notes: str = ""  # the student's notes on the topic, as text (M-27)


@dataclass(frozen=True)
class Candidate:
    """A draft that passed the code checks, in the forms stored."""

    item: QuestionItem
    key: AnswerKey
    chunk_ids: list[UUID]  # the passages it cites, in passage order
    signature: str  # normalized
    text: str  # the stem and options: what the gate embeds and hashes
    text_hash: str
    notes: bool = False  # it cites the student's notes too, or only them


# Prompts and checks (pure)


def question_text(item: QuestionItem) -> str:
    """The stem, then the options lettered A, B, ..."""
    options = [f"{LETTERS[i]}. {o}" for i, o in enumerate(item.options or [])]
    return "\n".join([item.stem_md, *options])


def sources_text(passages: str, notes: str) -> str:
    """The numbered passages, then the student's notes, each as data; either may be missing."""
    block = "The student's notes on this topic\n" + untrusted("student_notes", notes)
    return "\n\n".join(filter(None, [passages, block if notes else ""]))


def question_prompt(job: QuestionJob, avoid: Sequence[str], rejected: Sequence[str]) -> str:
    """The topic and the request, setups not to reuse, then the numbered passages and the
    student's notes."""
    topic = job.topic
    lines = [f"Topic: {topic.name}" + (f" (week {topic.week})" if topic.week else "")]
    if topic.description:
        lines.append(f"Description: {topic.description}")
    lines += [f"Objective: {o}" for o in topic.objectives]
    level = f"Write one {FORMAT_NAMES[job.format]} question at the {job.difficulty} level."
    lines += ["", "Request", level]
    if job.examples:
        cited = ", ".join(f"[C{n}]" for n in job.examples)
        lines.append(
            f"{cited} come from worked examples or past exams: follow their style and notation, "
            "but do not reuse their setups."
        )
    if rejected:
        lines.append(
            f"An independent check rejected a draft for this request ({', '.join(rejected)}). "
            "Write a different question without that problem."
        )
    rules = [
        "Plain, direct wording, with no filler." if job.style.concise else "",
        "No em dashes (—). Use commas, colons or full stops." if job.style.avoid_em_dashes else "",
    ]
    if any(rules):
        lines += ["", "Style", *filter(None, rules)]
    parts = ["\n".join(lines)]
    if avoid:
        setups = "\n\n".join(f"- {a}" for a in avoid)
        parts.append("Setups not to reuse\n" + untrusted("setups", setups))
    return "\n\n".join([*parts, sources_text(job.passages, job.notes)])


def rubric_points(rubric: Sequence[str], points: Decimal) -> list[RubricPoint]:
    """An even share of the points for each, to the cent; the last takes what rounding left."""
    share = (points / len(rubric)).quantize(Decimal("0.01"))
    last = points - share * (len(rubric) - 1)
    return [
        RubricPoint(id=f"R{i}", description=d, points=share if i < len(rubric) else last)
        for i, d in enumerate(rubric, start=1)
    ]


def candidate(draft: QuestionDraft, job: QuestionJob) -> Candidate | None:
    """The draft in the forms stored, or None when it is not the format asked for, cites no
    source it was given (a passage, or the student's notes), or has a short answer with no rubric.
    Citations to sources it was not given are dropped; em dashes go when the style says so."""
    sources = list(dict.fromkeys(n for n in draft.sources if 1 <= n <= len(job.chunk_ids)))
    notes = draft.from_notes and bool(job.notes)
    if draft.format != job.format or not (sources or notes):
        return None

    def clean(text: str) -> str:
        return plain_dashes(text.strip()) if job.style.avoid_em_dashes else text.strip()

    fmt = job.format
    choice = fmt in (QuestionFormat.mcq, QuestionFormat.multi)
    options = [clean(o) for o in draft.options] if choice else None
    correct = {i for c in draft.correct if (i := option_index(c)) is not None}
    rubric = [clean(r) for r in draft.rubric if r.strip()] if fmt == QuestionFormat.short else []
    if fmt == QuestionFormat.short and not rubric:
        return None
    reference = draft.reference_answer_md
    item = QuestionItem(stem_md=clean(draft.stem_md), options=options, points=POINTS)
    key = AnswerKey(
        correct_options=sorted(correct) if choice else None,
        tf_answer=draft.answer_true if fmt == QuestionFormat.tf else None,
        numeric_answer=draft.numeric_answer if fmt == QuestionFormat.math else None,
        reference_answer_md=clean(reference) if reference and not choice else None,
        rubric_points=rubric_points(rubric, POINTS) if rubric else [],
        worked_steps=[clean(s) for s in draft.worked_steps],
        hints=[clean(h) for h in draft.hints],
        convention_check=[clean(c) for c in draft.convention_check],
        misconceptions=[m.strip() for m in draft.misconceptions if m.strip()],
    )
    text = "\n".join([item.stem_md, *(options or [])])
    return Candidate(
        item,
        key,
        [job.chunk_ids[n - 1] for n in sources],
        novelty.signature_key(draft.structural_signature),
        text,
        novelty.mask_hash(text),
        notes,
    )


def solver_prompt(fmt: QuestionFormat, cand: Candidate, passages: str) -> str:
    """The question without its key, then the sources it cites."""
    question = untrusted("question", question_text(cand.item))
    return "\n\n".join([f"Format: {FORMAT_NAMES[fmt]}", f"Question\n{question}", passages])


def checker_prompt(
    fmt: QuestionFormat, cand: Candidate, solution: BlindSolution, passages: str
) -> str:
    """The question, its key, the blind answer, then the sources it cites."""
    key = cand.key
    lines = [f"Answer: {a}" for a in (key.numeric_answer, key.reference_answer_md) if a]
    lines += [f"Rubric point {p.id}: {p.description}" for p in key.rubric_points]
    lines += ["Steps:", *(f"{i}. {s}" for i, s in enumerate(key.worked_steps, start=1))]
    numeric = solution.answer_numeric
    answer = solution.answer_md or (str(numeric) if numeric is not None else "(no answer)")
    return "\n\n".join(
        [
            f"Format: {FORMAT_NAMES[fmt]}",
            "Question\n" + untrusted("question", question_text(cand.item)),
            "Key\n" + untrusted("answer_key", "\n".join(lines)),
            "Independent answer\n" + untrusted("independent_answer", answer),
            passages,
        ]
    )


def compare(fmt: QuestionFormat, key: AnswerKey, solution: BlindSolution) -> bool | None:
    """Whether the blind answer is the key's, where code can tell; None leaves it to key_checker
    (short answers, and math without a single number on both sides)."""
    if fmt in (QuestionFormat.mcq, QuestionFormat.multi):
        return {option_index(a) for a in solution.answer_options} == set(key.correct_options or [])
    if fmt == QuestionFormat.tf:
        return solution.answer_true is not None and solution.answer_true == key.tf_answer
    found, expected = solution.answer_numeric, key.numeric_answer
    if fmt == QuestionFormat.math and found is not None and expected is not None:
        return abs(found - expected) <= REL_TOL * abs(expected)
    return None


def reasons(match: bool | None, solution: BlindSolution, check: KeyCheck | None) -> list[str]:
    """Why the question fails verification, or nothing when it passes: a different answer, and
    every blocking issue either verifier raised. The issues stay in the verification record."""
    agreed = match if match is not None else (check is not None and check.agrees)
    raised: list[str] = [*solution.issues, *(check.issues if check else [])]
    blocking = [i for i in dict.fromkeys(raised) if i not in NOT_BLOCKING]
    return ([] if agreed else ["disagreed"]) + blocking


def models_used(checked: bool) -> dict[str, str]:
    """The registry model of each agent that ran, by role (the generator never downgrades)."""
    registry = get_registry()
    names = ["question_generator", "blind_solver", *(["key_checker"] if checked else [])]
    return {n: registry.model(registry.agents[n].role)[0] for n in names}


# The API


async def request_question(
    db: AsyncSession, user_id: UUID, topic_id: UUID, fmt: QuestionFormat, difficulty: Difficulty
) -> QuestionRequest:
    """Retrieve the topic's passages, then save the request and emit QuestionRequested. 404 for
    a topic that is not the user's; 409 when neither the course's indexed materials nor the
    student's notes cover it."""
    async with db.begin():
        course_id, _, hits = await materials.topic_passages(db, user_id, topic_id, PASSAGES)
        if not hits and not await materials.topic_note_text(db, user_id, topic_id):
            raise Conflict(
                "Questions are written from your materials and your notes, and neither covers "
                "this topic yet."
            )
        row = QuestionRequest(
            user_id=user_id,
            course_id=course_id,
            topic_id=topic_id,
            format=fmt,
            difficulty=difficulty,
            status=RequestStatus.generating,
            chunk_ids=[h.chunk_id for h in hits],
        )
        db.add(row)
        await db.flush()
        event = QuestionRequested(
            request_id=row.id,
            course_id=course_id,
            topic_id=topic_id,
            format=fmt,
            difficulty=difficulty,
        )
        await emit(db, new_event(event, aggregate_id=topic_id, user_id=user_id))
    return row


# The workflow's database work (consumers.py)


async def claim(request_id: UUID, user_id: UUID) -> QuestionJob | None:
    """None once the request is handled. A request whose course was archived since fails."""
    async with transaction() as db:
        row = await db.scalar(
            select(QuestionRequest).where(
                QuestionRequest.id == request_id, QuestionRequest.user_id == user_id
            )
        )
        if row is None or row.status != RequestStatus.generating:
            return None
        try:
            _, topic = await courses.topic_brief(db, user_id, row.topic_id)
        except NotFound:
            row.status, row.error_code = RequestStatus.failed, "error"
            return None
        style = await auth.style_settings(db, user_id)
        examples = await materials.example_chunks(db, user_id, row.chunk_ids)
        notes = await materials.topic_note_text(db, user_id, row.topic_id)
    passages = await materials.numbered_passages(user_id, row.chunk_ids)
    return QuestionJob(
        row.id,
        user_id,
        row.course_id,
        row.topic_id,
        row.format,
        row.difficulty,
        topic,
        style,
        list(row.chunk_ids),
        [n for n, c in enumerate(row.chunk_ids, start=1) if c in examples],
        passages,
        notes,
    )


async def gate(job: QuestionJob, cand: Candidate, vector: list[float]) -> GateResult:
    async with transaction() as db:
        found = await novelty.neighbors(
            db,
            job.user_id,
            job.course_id,
            [job.topic_id],
            text_hash=cand.text_hash,
            signature=cand.signature,
            vector=vector,
        )
    return novelty.decide(found)


async def _handled(db: AsyncSession, job: QuestionJob) -> QuestionRequest | None:
    """The request, locked, while it is still generating; None once handled (a replayed step)
    or gone with its topic."""
    row = await db.get(QuestionRequest, job.request_id, with_for_update=True)
    return row if row is not None and row.status == RequestStatus.generating else None


@dataclass(frozen=True)
class Verified:
    """A candidate and how its verification went, as save() stores it."""

    cand: Candidate
    vector: list[float]
    gate: GateResult
    solution: BlindSolution
    check: KeyCheck | None
    reasons: list[str]  # empty when it passed
    earlier: list[list[str]]  # each dropped draft's reasons


async def save(job: QuestionJob, done: Verified) -> UUID | None:
    """Store the question, active when it passed and quarantined when not, mark the request ready
    and emit QuestionReady or QuestionQuarantined."""
    passed = not done.reasons
    async with transaction() as db:
        # Topic first, as its deletion takes it first: locked against deletion until commit.
        if not await courses.lock_topics(db, job.user_id, [job.topic_id]):
            return None
        request = await _handled(db, job)
        if request is None:
            return None
        record = VerificationRecord(
            solution=done.solution,
            method="deterministic" if done.check is None else "key_checker",
            key_check=done.check,
            reason_codes=done.reasons,
            similarity=done.gate.similarity,
            models=models_used(done.check is not None),
            earlier=done.earlier,
        )
        question = Question(
            user_id=job.user_id,
            course_id=job.course_id,
            format=job.format,
            difficulty=job.difficulty,
            item=done.cand.item,
            answer_key=done.cand.key,
            structural_signature=done.cand.signature,
            stem_mask_hash=done.cand.text_hash,
            embedding=done.vector,
            status=QuestionStatus.active if passed else QuestionStatus.quarantined,
            verification=record,
            verified_by=VerifiedBy.verifier if passed else None,
            difficulty_rating=RATING[job.difficulty],
            source_chunk_ids=done.cand.chunk_ids,
            source_note_text=job.notes if done.cand.notes else None,
        )
        db.add(question)
        await db.flush()
        db.add(
            QuestionTopic(
                question_id=question.id, topic_id=job.topic_id, user_id=job.user_id, weight=1.0
            )
        )
        request.status, request.question_id = RequestStatus.ready, question.id
        topics = [job.topic_id]
        event = (
            QuestionReady(
                question_id=question.id,
                course_id=job.course_id,
                topic_ids=topics,
                format=job.format,
                difficulty=job.difficulty,
            )
            if passed
            else QuestionQuarantined(
                question_id=question.id,
                course_id=job.course_id,
                topic_ids=topics,
                reason_codes=done.reasons,
                by="verifier",
            )
        )
        await emit(db, new_event(event, aggregate_id=question.id, user_id=job.user_id))
    return question.id


async def fail(job: QuestionJob, reason: str) -> None:
    async with transaction() as db:
        request = await _handled(db, job)
        if request is None:
            return
        request.status, request.error_code = RequestStatus.failed, reason
        event = QuestionFailed(
            request_id=request.id,
            course_id=job.course_id,
            topic_id=job.topic_id,
            reason_code=reason,
        )
        await emit(db, new_event(event, aggregate_id=job.topic_id, user_id=job.user_id))
