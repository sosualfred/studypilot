"""question_pipeline (AI.md 13): M-10's pipeline on the real models, in two kinds of case.

- Generated: question_generator on a topic of the retrieval corpus's courses, from passages
  retrieved as the app retrieves them, then the code checks, the novelty gate against the corpus
  and the verifiers, once each. Scored on whether the first draft is valid, novel and verified.
- Gold: a question with its official answer. blind_solver answers it once, and the verification
  runs with the official key and with a wrong one: the case's `wrong_answer_md`, or the next
  option, the other truth value or twice the number. Official keys that pass and wrong keys that
  are caught give answer-key correctness (of the keys verification passes, the share that are
  right) and quarantine precision (of the keys it rejects, the share that are wrong).

datasets/question_pipeline/cases.yaml holds the generated cases and a few gold smoke cases on
the corpus's topics. Past midterms with official solutions go in
evals/data/question_pipeline/gold.yaml, private and git-ignored, and join the run when present.

Passages come from the retrieval suite's corpus, loaded into a throwaway pgvector Postgres. The
corpus has no topic tags, so retrieval runs without the topic filter, as for the style suite."""

import asyncio
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

from pydantic import BaseModel
from pydantic_evals import Dataset
from pydantic_evals.evaluators import (
    Evaluator,
    EvaluatorContext,
    ReportEvaluator,
    ReportEvaluatorContext,
)
from pydantic_evals.reporting import EvaluationReport, ReportAnalysis, ScalarResult
from testcontainers.community.postgres import PostgresContainer

from evals import retrieval
from studypilot.ai.embeddings import embed_passages
from studypilot.ai.run import run_unmetered
from studypilot.auth.schemas import StyleSettings
from studypilot.core.db import transaction
from studypilot.core.ids import new_id
from studypilot.courses.service import TopicBrief
from studypilot.materials.service import EXAMPLE_KINDS, numbered_passages, retrieve, topic_query
from studypilot.practice import questions
from studypilot.practice.agents import blind_solver, key_checker, question_generator
from studypilot.practice.ai_schemas import BlindSolution, Format, QuestionDraft
from studypilot.practice.models import Difficulty, QuestionFormat
from studypilot.practice.questions import Candidate, QuestionJob

HERE = Path(__file__).parent
CASES = HERE / "datasets" / "question_pipeline" / "cases.yaml"
GOLD = HERE / "data" / "question_pipeline" / "gold.yaml"


class Gold(BaseModel):
    """A question with its official answer, in the fields QuestionDraft names them."""

    stem_md: str
    options: list[str] = []
    correct: list[str] = []  # mcq, multi: letters
    answer_true: bool | None = None  # tf
    numeric_answer: Decimal | None = None  # math
    reference_answer_md: str | None = None  # short, and math without a single number
    rubric: list[str] = []  # short
    wrong_answer_md: str | None = None  # short and math without a number: a wrong key


class Inputs(BaseModel):
    course: str  # the course code
    topic: str
    objectives: list[str] = []
    format: Format = "mcq"
    difficulty: Difficulty = Difficulty.apply
    gold: Gold | None = None


class Outcome(BaseModel):
    draft: QuestionDraft | None = None  # generated cases
    valid: bool = True  # the draft passed the code checks
    novel: bool | None = None  # generated cases: it passed the gate
    similarity: float | None = None
    solution: BlindSolution | None = None
    reasons: list[str] = []  # why verification rejected it (gold: with the official key)
    wrong_reasons: list[str] | None = None  # gold: the same with the wrong key


def wrong_key(cand: Candidate, gold: Gold, fmt: QuestionFormat) -> Candidate | None:
    """The candidate with a wrong answer in its key; None when the case gives no way to."""
    key = cand.key
    options = len(cand.item.options or [])
    if fmt == QuestionFormat.mcq and key.correct_options:
        update = {"correct_options": [(key.correct_options[0] + 1) % options]}
    elif fmt == QuestionFormat.multi and key.correct_options:
        picked = key.correct_options
        grown = sorted({*picked, (picked[0] + 1) % options})
        update = {"correct_options": picked[1:] if len(picked) > 1 else grown}
    elif fmt == QuestionFormat.tf and key.tf_answer is not None:
        update = {"tf_answer": not key.tf_answer}
    elif fmt == QuestionFormat.math and key.numeric_answer is not None:
        update = {"numeric_answer": key.numeric_answer * 2 or Decimal(1)}
    elif gold.wrong_answer_md:
        rubric = questions.rubric_points([gold.wrong_answer_md], questions.POINTS)
        rubric = rubric if key.rubric_points else []
        update = {"reference_answer_md": gold.wrong_answer_md, "rubric_points": rubric}
    else:
        return None
    return replace(cand, key=key.model_copy(update=update))


def gold_draft(gold: Gold, fmt: Format, passages: int) -> QuestionDraft:
    """The gold question as if the generator had written it, citing every passage."""
    return QuestionDraft(
        format=fmt,
        stem_md=gold.stem_md,
        options=gold.options,
        correct=gold.correct,
        answer_true=gold.answer_true,
        numeric_answer=gold.numeric_answer,
        reference_answer_md=gold.reference_answer_md,
        rubric=gold.rubric,
        worked_steps=["The official solution."],
        hints=["-", "-", "-"],
        sources=list(range(1, passages + 1)),
        structural_signature="gold",
    )


async def verdict(
    job: QuestionJob, cand: Candidate, solution: BlindSolution, cited: str
) -> list[str]:
    """The workflow's comparison: code where it can tell, else key_checker."""
    match = questions.compare(job.format, cand.key, solution)
    check = None
    if match is None:
        prompt = questions.checker_prompt(job.format, cand, solution, cited)
        check = await run_unmetered(key_checker, prompt, deps=None)
    return questions.reasons(match, solution, check)


def score(inputs: Inputs, out: Outcome) -> dict[str, bool]:
    if inputs.gold is None:
        verified = out.valid and bool(out.novel) and not out.reasons
        return {"valid": out.valid, "novel": bool(out.novel), "verified": verified}
    scores = {"official_passed": not out.reasons}
    if out.wrong_reasons is not None:
        scores["wrong_caught"] = bool(out.wrong_reasons)
    return scores


@dataclass
class Checks(Evaluator[Inputs, Outcome, None]):
    def evaluate(self, ctx: EvaluatorContext[Inputs, Outcome, None]) -> dict[str, bool]:
        return score(ctx.inputs, ctx.output)


def ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


class Totals(ReportEvaluator[Inputs, Outcome, None]):
    """Over every case in the run; a case whose task failed counts against it."""

    def evaluate(self, ctx: ReportEvaluatorContext[Inputs, Outcome, None]) -> list[ReportAnalysis]:
        made = [c for c in ctx.report.cases if c.inputs.gold is None]
        gold = [score(c.inputs, c.output) for c in ctx.report.cases if c.inputs.gold is not None]
        failed = [f for f in ctx.report.failures if f.inputs.gold is None]
        generated = len(made) + len(failed)
        scores = [score(c.inputs, c.output) for c in made]
        passed = sum(g["official_passed"] for g in gold)
        slipped = sum(not g["wrong_caught"] for g in gold if "wrong_caught" in g)
        caught = sum(g.get("wrong_caught", False) for g in gold)
        totals = {
            "novelty_pass_rate": ratio(sum(s["novel"] for s in scores), generated),
            "verified_first_try": ratio(sum(s["verified"] for s in scores), generated),
            "key_correctness": ratio(passed, passed + slipped),
            "quarantine_precision": ratio(caught, caught + len(gold) - passed),
        }
        return [ScalarResult(title=k, value=v) for k, v in totals.items() if v is not None]


def dataset() -> Dataset[Inputs, Outcome, None]:
    cases = list(Dataset[Inputs, Outcome, None].from_file(CASES).cases)
    if GOLD.exists():
        cases += Dataset[Inputs, Outcome, None].from_file(GOLD).cases
    return Dataset[Inputs, Outcome, None](
        name="question_pipeline", cases=cases, evaluators=[Checks()], report_evaluators=[Totals()]
    )


async def run() -> EvaluationReport[Inputs, Outcome, None]:
    suite = dataset()
    lines = retrieval.CORPUS.read_text().splitlines()
    rows = [retrieval.ChunkRow.model_validate_json(line) for line in lines]
    with PostgresContainer(retrieval.PG_IMAGE, driver="asyncpg") as pg:
        retrieval.point_app_at(pg.get_connection_url())
        await asyncio.to_thread(retrieval.migrate)
        user_id, courses = await retrieval.load(rows)

        async def task(inputs: Inputs) -> Outcome:
            topic = TopicBrief(new_id(), inputs.topic, None, None, tuple(inputs.objectives))
            course_id = courses[inputs.course]
            async with transaction() as session:
                hits = await retrieve(
                    session,
                    user_id,
                    course_id,
                    topic_query(topic),
                    exclude_active_assignments=True,
                    limit=questions.PASSAGES,
                )
            chunk_ids = [h.chunk_id for h in hits]
            job = QuestionJob(
                new_id(),
                user_id,
                course_id,
                topic.id,
                QuestionFormat(inputs.format),
                inputs.difficulty,
                topic,
                StyleSettings(),
                chunk_ids,
                [n for n, h in enumerate(hits, start=1) if h.kind in EXAMPLE_KINDS],
                await numbered_passages(user_id, chunk_ids),
            )
            out = Outcome()
            if inputs.gold is None:
                prompt = questions.question_prompt(job, [], [])
                draft = await run_unmetered(question_generator, prompt, deps=None)
                cand = questions.candidate(draft, job)
                if cand is None:
                    return Outcome(draft=draft, valid=False)
                [vector] = await asyncio.to_thread(embed_passages, [cand.text])
                gate = await questions.gate(job, cand, vector)
                out = Outcome(draft=draft, novel=gate.passed, similarity=gate.similarity)
            else:
                cand = questions.candidate(gold_draft(inputs.gold, inputs.format, len(hits)), job)
                if cand is None:
                    raise ValueError("a gold case must be a valid question")
            cited = await numbered_passages(user_id, cand.chunk_ids)
            solve = questions.solver_prompt(job.format, cand, cited)
            solution = await run_unmetered(blind_solver, solve, deps=None)
            out = out.model_copy(
                update={"solution": solution, "reasons": await verdict(job, cand, solution, cited)}
            )
            if inputs.gold and (wrong := wrong_key(cand, inputs.gold, job.format)):
                out.wrong_reasons = await verdict(job, wrong, solution, cited)
            return out

        return await suite.evaluate(task, max_concurrency=3)
