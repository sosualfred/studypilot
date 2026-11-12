"""deadline_extraction (AI.md 13): the production prompt, agent and time normalization on real
captures, scored against the events as the student would enter them."""

from dataclasses import astuple, dataclass
from datetime import date, datetime, time
from decimal import Decimal
from difflib import SequenceMatcher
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

from studypilot.ai.run import run_unmetered
from studypilot.capture.agents import deadline_extractor
from studypilot.capture.ai_schemas import AcademicEventCandidate
from studypilot.capture.inputs import extraction_context, model_image, prompt_parts, render_pdf
from studypilot.capture.models import CaptureKind, EventType
from studypilot.capture.normalize import EASTERN, event_times, resolve_timezone
from studypilot.capture.uploads import check_file

HERE = Path(__file__).parent
DATA = HERE / "data" / "deadline_extraction"  # git-ignored, `just evals-sync`
CASES = HERE / "datasets" / "deadline_extraction" / "cases.yaml"
SAME_TITLE = 0.5  # title similarity at which two events are the same even on different days


class Course(BaseModel):
    code: str
    title: str | None = None


class Term(BaseModel):
    key: str
    starts_on: date
    ends_on: date


class Inputs(BaseModel):
    file: str | None = None  # under evals/data/deadline_extraction/
    text: str | None = None  # a pasted-text capture, when there is no file
    today: date  # the capture day, which relative dates ("next Friday") resolve against
    timezone: str = EASTERN
    courses: list[Course] = []
    terms: list[Term] = []


class Event(BaseModel):
    """An event in local wall time. A date with no time is an all-day event."""

    type: EventType
    title: str
    due: datetime | date | None = None  # submissions
    start: datetime | date | None = None  # sittings: exams, quizzes, presentations
    weight_pct: Decimal | None = None


class Events(BaseModel):
    events: list[Event]


def _when(event: Event) -> datetime | date | None:
    return event.due or event.start


def _day(event: Event) -> date | None:
    when = _when(event)
    return when.date() if isinstance(when, datetime) else when


def _time(event: Event) -> time | None:
    when = _when(event)
    return when.time() if isinstance(when, datetime) else None


def _similarity(a: str, b: str) -> float:
    return SequenceMatcher(
        None, " ".join(a.casefold().split()), " ".join(b.casefold().split())
    ).ratio()


@dataclass(frozen=True)
class Score:
    """Counts for one case or a whole run; field counts are over matched events."""

    expected: int = 0
    predicted: int = 0
    matched: int = 0
    date: int = 0
    time: int = 0
    type: int = 0
    weight: int = 0
    title: float = 0.0  # summed title similarity

    def __add__(self, other: "Score") -> "Score":
        return Score(*(a + b for a, b in zip(astuple(self), astuple(other), strict=True)))

    def metrics(self) -> dict[str, float]:
        """Precision and recall (1.0 when there is nothing to get wrong), then per-field accuracy
        and mean title similarity when anything matched."""
        out = {
            "precision": self.matched / self.predicted if self.predicted else 1.0,
            "recall": self.matched / self.expected if self.expected else 1.0,
        }
        if self.matched:
            fields = {f: getattr(self, f) for f in ("date", "time", "type", "weight")}
            out |= {f: n / self.matched for f, n in fields.items()}
            out["title_similarity"] = self.title / self.matched
        return out


def score(expected: list[Event], predicted: list[Event]) -> Score:
    """Pair events (a similar title, or the same day and type), closest pairs first, then count
    the fields each pair gets right."""
    # ponytail: greedy by pair score, not an optimal assignment; fine for ~20 events a capture.
    pairs = sorted(
        (
            (
                _similarity(e.title, p.title)
                + 0.5 * (_day(e) == _day(p))
                + 0.25 * (e.type == p.type),
                i,
                j,
            )
            for i, e in enumerate(expected)
            for j, p in enumerate(predicted)
        ),
        reverse=True,
    )
    used_e: set[int] = set()
    used_p: set[int] = set()
    total = Score(expected=len(expected), predicted=len(predicted))
    for _, i, j in pairs:
        e, p = expected[i], predicted[j]
        same_slot = _day(e) == _day(p) and e.type == p.type
        if (
            i in used_e
            or j in used_p
            or not (same_slot or _similarity(e.title, p.title) >= SAME_TITLE)
        ):
            continue
        used_e.add(i)
        used_p.add(j)
        total += Score(
            matched=1,
            date=_day(e) == _day(p),
            time=_time(e) == _time(p),
            type=e.type == p.type,
            weight=e.weight_pct == p.weight_pct,
            title=_similarity(e.title, p.title),
        )
    return total


def _local(candidate: AcademicEventCandidate, tz: str) -> Event:
    """The candidate through the production conversion to UTC, then back to local wall time."""
    times = event_times(
        candidate, resolve_timezone(candidate.timezone_text, course_tz=tz, user_tz=tz)
    )

    def local(at: datetime | None) -> datetime | date | None:
        if at is None:
            return None
        wall = at.astimezone(ZoneInfo(tz))
        return wall.date() if times.all_day else wall.replace(tzinfo=None)

    return Event(
        type=candidate.type,
        title=candidate.title,
        due=local(times.due_at),
        start=local(times.start_at),
        weight_pct=candidate.weight_pct,
    )


async def extract(inputs: Inputs) -> Events:
    """Build the prompt as the extraction workflow does (uploads are checked and re-encoded the
    same way) and run the agent on the production model and settings."""
    tz = inputs.timezone
    context = extraction_context(
        datetime.combine(inputs.today, time(12), ZoneInfo(tz)),
        tz,
        [(c.code, c.title) for c in inputs.courses],
        [(t.key, t.starts_on, t.ends_on) for t in inputs.terms],
    )
    if inputs.file is None:
        prompt = prompt_parts(context, text=inputs.text or "")
    else:
        checked = check_file((DATA / inputs.file).read_bytes(), inputs.file)
        if checked.kind == CaptureKind.pdf:
            prompt = prompt_parts(context, pages=render_pdf(checked.data))
        else:
            prompt = prompt_parts(context, image=model_image(checked.data, checked.mime))
    output = await run_unmetered(deadline_extractor, prompt, deps=None)
    return Events(events=[_local(c, tz) for c in output.candidates])


def _expected(case: object) -> list[Event]:
    expected: Events | None = getattr(case, "expected_output", None)
    return expected.events if expected else []


@dataclass
class CaseScore(Evaluator[Inputs, Events, None]):
    def evaluate(self, ctx: EvaluatorContext[Inputs, Events, None]) -> dict[str, float]:
        return score(_expected(ctx), ctx.output.events).metrics()


@dataclass
class Totals(ReportEvaluator[Inputs, Events, None]):
    """Micro-averaged over every event in the run; a case that failed found nothing."""

    def evaluate(self, ctx: ReportEvaluatorContext[Inputs, Events, None]) -> list[ReportAnalysis]:
        total = sum((score(_expected(c), c.output.events) for c in ctx.report.cases), Score())
        total = sum((Score(expected=len(_expected(f))) for f in ctx.report.failures), total)
        return [ScalarResult(title=k, value=round(v, 3)) for k, v in total.metrics().items()]


def dataset(cases: list[Case[Inputs, Events, None]] | None = None) -> Dataset[Inputs, Events, None]:
    """The suite with its evaluators; the cases come from cases.yaml unless given."""
    if cases is None:
        cases = Dataset[Inputs, Events, None].from_file(CASES).cases
    return Dataset[Inputs, Events, None](
        name="deadline_extraction",
        cases=cases,
        evaluators=[CaseScore()],
        report_evaluators=[Totals()],
    )


async def run() -> EvaluationReport[Inputs, Events, None]:
    return await dataset().evaluate(extract, max_concurrency=4)
