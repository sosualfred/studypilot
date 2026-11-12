"""outline_extraction (AI.md 13): the production prompt and agent on real course outlines, scored
against the grading scheme as the student would enter it."""

from dataclasses import astuple, dataclass
from datetime import date, datetime, time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import (
    Evaluator,
    EvaluatorContext,
    ReportEvaluator,
    ReportEvaluatorContext,
)
from pydantic_evals.reporting import EvaluationReport, ReportAnalysis, ScalarResult

from evals.deadline_extraction import Course, Term, similarity
from studypilot.ai.run import run_unmetered
from studypilot.capture.inputs import extraction_context, prompt_parts, render_pdf
from studypilot.capture.normalize import EASTERN
from studypilot.courses.agents import outline_extractor

HERE = Path(__file__).parent
DATA = HERE / "data" / "outline_extraction"  # git-ignored, `just evals-sync`
CASES = HERE / "datasets" / "outline_extraction" / "cases.yaml"
SAME_NAME = 0.5  # name similarity at which two components are the same even if weights differ


class Inputs(BaseModel):
    file: str  # a PDF under evals/data/outline_extraction/
    today: date  # a day in the term, as when the outline was uploaded
    timezone: str = EASTERN
    course: Course
    terms: list[Term] = []


class Component(BaseModel):
    name: str
    weight_pct: Decimal
    item_count: int = 1
    is_bonus: bool = False


class Cutoff(BaseModel):
    letter: str
    min_pct: Decimal


class Outline(BaseModel):
    components: list[Component]
    letter_cutoffs: list[Cutoff] | None = None  # None when the outline has none


@dataclass(frozen=True)
class Score:
    """Counts for one outline or a whole run."""

    expected: int = 0  # components
    predicted: int = 0
    found: int = 0  # matched with the right weight
    items: int = 0  # found with the right item count
    weight_sum: int = 0  # outlines whose non-bonus weights add up as expected
    cutoffs: int = 0  # outlines with the right cutoffs, or rightly none
    outlines: int = 0

    def __add__(self, other: "Score") -> "Score":
        return Score(*(a + b for a, b in zip(astuple(self), astuple(other), strict=True)))

    def metrics(self) -> dict[str, float]:
        out = {
            "components_found": self.found / self.expected if self.expected else 1.0,
            "component_precision": self.found / self.predicted if self.predicted else 1.0,
        }
        if self.found:
            out["item_count"] = self.items / self.found
        if self.outlines:
            out["weight_sum"] = self.weight_sum / self.outlines
            out["cutoffs"] = self.cutoffs / self.outlines
        return out


def _sum(components: list[Component]) -> Decimal:
    return sum((c.weight_pct for c in components if not c.is_bonus), Decimal(0))


def _cutoffs(outline: Outline) -> set[tuple[str, Decimal]]:
    return {(c.letter.strip().upper(), c.min_pct) for c in outline.letter_cutoffs or []}


def score(expected: Outline, predicted: Outline) -> Score:
    """Pair components (a similar name, or the same weight), closest pairs first. A component is
    found when its pair has the expected weight."""
    # ponytail: greedy by pair score, not an optimal assignment; fine for ~10 components.
    pairs = sorted(
        (
            (similarity(e.name, p.name) + 0.5 * (e.weight_pct == p.weight_pct), i, j)
            for i, e in enumerate(expected.components)
            for j, p in enumerate(predicted.components)
        ),
        reverse=True,
    )
    used_e: set[int] = set()
    used_p: set[int] = set()
    found = items = 0
    for _, i, j in pairs:
        e, p = expected.components[i], predicted.components[j]
        same_weight = e.weight_pct == p.weight_pct
        if (
            i in used_e
            or j in used_p
            or not (same_weight or similarity(e.name, p.name) >= SAME_NAME)
        ):
            continue
        used_e.add(i)
        used_p.add(j)
        found += same_weight
        items += same_weight and e.item_count == p.item_count
    return Score(
        expected=len(expected.components),
        predicted=len(predicted.components),
        found=found,
        items=items,
        weight_sum=_sum(expected.components) == _sum(predicted.components),
        cutoffs=_cutoffs(expected) == _cutoffs(predicted),
        outlines=1,
    )


async def extract(inputs: Inputs) -> Outline:
    """Build the prompt as the extraction workflow does and run the agent on the production model
    and settings."""
    tz = inputs.timezone
    context = extraction_context(
        datetime.combine(inputs.today, time(12), ZoneInfo(tz)),
        tz,
        [(inputs.course.code, inputs.course.title)],
        [(t.key, t.starts_on, t.ends_on) for t in inputs.terms],
    )
    pages = render_pdf((DATA / inputs.file).read_bytes())
    output = await run_unmetered(outline_extractor, prompt_parts(context, pages=pages), deps=None)
    return Outline(
        components=[
            Component(
                name=c.name, weight_pct=c.weight_pct, item_count=c.item_count, is_bonus=c.is_bonus
            )
            for c in output.components
        ],
        letter_cutoffs=[Cutoff(letter=c.letter, min_pct=c.min_pct) for c in output.letter_cutoffs]
        if output.letter_cutoffs
        else None,
    )


def _expected(case: object) -> Outline:
    expected: Outline | None = getattr(case, "expected_output", None)
    return expected or Outline(components=[])


@dataclass
class CaseScore(Evaluator[Inputs, Outline, None]):
    def evaluate(self, ctx: EvaluatorContext[Inputs, Outline, None]) -> dict[str, float]:
        return score(_expected(ctx), ctx.output).metrics()


@dataclass
class Totals(ReportEvaluator[Inputs, Outline, None]):
    """Components micro-averaged over the run, weight sum and cutoffs per outline. An outline
    whose task failed found nothing."""

    def evaluate(self, ctx: ReportEvaluatorContext[Inputs, Outline, None]) -> list[ReportAnalysis]:
        total = sum((score(_expected(c), c.output) for c in ctx.report.cases), Score())
        for f in ctx.report.failures:
            total += Score(expected=len(_expected(f).components), outlines=1)
        return [ScalarResult(title=k, value=round(v, 3)) for k, v in total.metrics().items()]


def dataset(
    cases: list[Case[Inputs, Outline, None]] | None = None,
) -> Dataset[Inputs, Outline, None]:
    """The suite with its evaluators; the cases come from cases.yaml unless given."""
    if cases is None:
        cases = Dataset[Inputs, Outline, None].from_file(CASES).cases
    return Dataset[Inputs, Outline, None](
        name="outline_extraction",
        cases=cases,
        evaluators=[CaseScore()],
        report_evaluators=[Totals()],
    )


async def run() -> EvaluationReport[Inputs, Outline, None]:
    return await dataset().evaluate(extract, max_concurrency=2)
