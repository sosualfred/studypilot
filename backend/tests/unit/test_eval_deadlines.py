"""deadline_extraction eval: matching and scoring, and the task on a fake model (P0-16)."""

from datetime import date, datetime
from decimal import Decimal
from io import StringIO

from pydantic_evals import Case
from pydantic_evals.reporting import EvaluationReportAdapter
from rich.console import Console

from evals import deadline_extraction as suite
from evals.deadline_extraction import Event, Score, score
from studypilot.ai.testing import model_returning
from studypilot.capture.agents import deadline_extractor
from studypilot.capture.ai_schemas import AcademicEventCandidate, DeadlineExtraction
from studypilot.capture.models import EventType
from studypilot.core.refs import SourceRef


def wall(iso: str) -> datetime:
    """A naive local wall time, as cases are written."""
    return datetime.fromisoformat(iso)


A1 = Event(
    type=EventType.assignment,
    title="Assignment 1",
    due=wall("2026-09-25T23:59"),
    weight_pct=Decimal(10),
)
MIDTERM = Event(
    type=EventType.midterm,
    title="Midterm",
    start=wall("2026-10-15T18:00"),
    weight_pct=Decimal(25),
)
FINAL = Event(type=EventType.exam, title="Final exam", start=date(2026, 12, 10))


def test_the_same_events_in_any_order_score_perfectly() -> None:
    assert score([A1, MIDTERM, FINAL], [FINAL, A1, MIDTERM]) == Score(3, 3, 3, 3, 3, 3, 3, 3.0)


def test_misses_and_extras_lower_recall_and_precision() -> None:
    quiz = Event(type=EventType.quiz, title="Quiz 1", due=wall("2026-11-01T10:00"))
    s = score([A1, MIDTERM], [A1.model_copy(update={"title": "A1"}), quiz])
    metrics = s.metrics()
    assert (s.matched, metrics["precision"], metrics["recall"]) == (1, 0.5, 0.5)
    assert metrics["title_similarity"] < 0.5  # "A1" matched by its day and type


def test_a_wrong_day_is_still_the_same_event_with_a_wrong_date() -> None:
    late = A1.model_copy(update={"due": wall("2026-09-26T23:59")})
    s = score([A1], [late])
    assert (s.matched, s.date, s.time) == (1, 0, 1)


def test_a_time_on_an_all_day_event_is_a_wrong_time() -> None:
    timed = FINAL.model_copy(update={"start": wall("2026-12-10T09:00")})
    s = score([FINAL], [timed])
    assert (s.matched, s.date, s.time) == (1, 1, 0)


def test_weights_compare_as_decimals_and_a_missing_weight_is_wrong() -> None:
    same = A1.model_copy(update={"weight_pct": Decimal("10.00")})
    missing = MIDTERM.model_copy(update={"weight_pct": None})
    assert score([A1, MIDTERM], [same, missing]).weight == 1


def test_matching_pairs_each_event_with_its_closest_prediction() -> None:
    q2 = Event(type=EventType.quiz, title="Quiz 2", due=wall("2026-10-02T10:00"))
    q3 = Event(type=EventType.quiz, title="Quiz 3", due=wall("2026-10-09T10:00"))
    assert score([q2, q3], [q3, q2]).date == 2


def test_unrelated_events_do_not_match() -> None:
    s = score([A1], [FINAL])
    assert (s.matched, s.metrics()) == (0, {"precision": 0.0, "recall": 0.0})


def test_nothing_expected_and_nothing_found_is_perfect() -> None:
    assert score([], []).metrics() == {"precision": 1.0, "recall": 1.0}


def test_the_committed_cases_load() -> None:
    assert suite.dataset().cases


def candidate(**fields: object) -> AcademicEventCandidate:
    return AcademicEventCandidate.model_validate({"source": SourceRef(kind="text"), **fields})


async def test_the_task_runs_the_production_pipeline_and_reports_totals() -> None:
    """Local wall times go through the production UTC conversion and back, unchanged."""
    case = Case(
        name="text",
        inputs=suite.Inputs(text="COMP 6411 deadlines.", today=date(2026, 9, 2)),
        expected_output=suite.Events(events=[A1, MIDTERM, FINAL]),
    )
    found = DeadlineExtraction(
        candidates=[
            candidate(
                type="assignment", title="Assignment 1", due_local="2026-09-25T23:59", weight_pct=10
            ),
            candidate(
                type="midterm",
                title="Midterm",
                start_local="2026-10-15T18:00",
                end_local="2026-10-15T20:00",
                weight_pct=25,
            ),
            candidate(
                type="exam", title="Final Exam", start_local="2026-12-10T00:00", date_only=True
            ),
            candidate(type="quiz", title="Quiz 1", due_local="2026-11-01T10:00"),
        ]
    )
    with deadline_extractor.override(model=model_returning(found)):
        report = await suite.dataset([case]).evaluate(suite.extract, progress=False)
    assert not report.failures
    totals = {a.title: getattr(a, "value", None) for a in report.analyses}
    assert totals == {
        "precision": 0.75,
        "recall": 1.0,
        "date": 1.0,
        "time": 1.0,
        "type": 1.0,
        "weight": 1.0,
        "title_similarity": 1.0,
    }
    assert report.cases[0].scores["recall"].value == 1.0

    saved = EvaluationReportAdapter.validate_json(EvaluationReportAdapter.dump_json(report))
    out = StringIO()
    report.print(baseline=saved, console=Console(file=out, width=200))  # what `just evals` does
    assert "precision" in out.getvalue()
