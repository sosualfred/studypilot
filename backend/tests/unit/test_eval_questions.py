"""question_pipeline eval (M-10): the committed cases, wrong keys, scoring and the totals."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

from pydantic_evals.evaluators import ReportEvaluatorContext
from pydantic_evals.reporting import EvaluationReport, ReportCase

from evals import question_pipeline as suite
from evals.question_pipeline import Gold, Inputs, Outcome, Totals, gold_draft, score, wrong_key
from studypilot.auth.schemas import StyleSettings
from studypilot.courses.service import TopicBrief
from studypilot.practice import questions
from studypilot.practice.models import Difficulty, QuestionFormat
from studypilot.practice.questions import QuestionJob


def job(fmt: QuestionFormat) -> QuestionJob:
    topic = TopicBrief(uuid4(), "Gradient descent", None, None, ())
    chunks = [uuid4(), uuid4()]
    return QuestionJob(
        uuid4(),
        uuid4(),
        uuid4(),
        topic.id,
        fmt,
        Difficulty.apply,
        topic,
        StyleSettings(),
        chunks,
        [],
        "",
    )


def test_the_committed_cases_load_and_their_gold_is_valid() -> None:
    cases = suite.dataset().cases
    assert len(cases) == 10
    gold = [c for c in cases if c.inputs.gold]
    assert len(gold) == 4
    for case in gold:
        assert case.inputs.gold
        draft = gold_draft(case.inputs.gold, case.inputs.format, 2)
        cand = questions.candidate(draft, job(QuestionFormat(case.inputs.format)))
        assert cand is not None, case.name
        assert wrong_key(cand, case.inputs.gold, QuestionFormat(case.inputs.format)), case.name


def test_wrong_keys() -> None:
    def wrong(fmt: str, gold: Gold) -> Any:
        cand = questions.candidate(gold_draft(gold, fmt, 2), job(QuestionFormat(fmt)))  # type: ignore[arg-type]
        assert cand is not None
        made = wrong_key(cand, gold, QuestionFormat(fmt))
        return made and made.key

    options = ["a", "b", "c", "d"]
    assert wrong("mcq", Gold(stem_md="?", options=options, correct=["D"])).correct_options == [0]
    multi = Gold(stem_md="?", options=options, correct=["A", "C"])
    assert wrong("multi", multi).correct_options == [2]
    assert wrong("multi", multi.model_copy(update={"correct": ["B"]})).correct_options == [1, 2]
    assert wrong("tf", Gold(stem_md="?", answer_true=True)).tf_answer is False
    assert wrong(
        "math", Gold(stem_md="?", numeric_answer=Decimal("2.4"))
    ).numeric_answer == Decimal("4.8")
    assert wrong("math", Gold(stem_md="?", numeric_answer=Decimal(0))).numeric_answer == 1
    short = Gold(stem_md="?", reference_answer_md="Right.", rubric=["R"], wrong_answer_md="Wrong.")
    key = wrong("short", short)
    assert (key.reference_answer_md, [p.description for p in key.rubric_points]) == (
        "Wrong.",
        ["Wrong."],
    )
    no_wrong = short.model_copy(update={"wrong_answer_md": None})
    assert wrong("short", no_wrong) is None


def case(inputs: Inputs, output: Outcome) -> ReportCase[Inputs, Outcome, None]:
    return ReportCase(
        name="c",
        inputs=inputs,
        metadata=None,
        expected_output=None,
        output=output,
        metrics={},
        attributes={},
        scores={},
        labels={},
        assertions={},
        task_duration=0,
        total_duration=0,
    )


def test_scores_and_totals() -> None:
    made = Inputs(course="SOEN 6431", topic="Debt")
    gold = made.model_copy(update={"gold": Gold(stem_md="?", answer_true=True), "format": "tf"})
    assert score(made, Outcome(novel=True)) == {"valid": True, "novel": True, "verified": True}
    assert score(made, Outcome(novel=True, reasons=["disagreed"]))["verified"] is False
    assert score(made, Outcome(valid=False)) == {"valid": False, "novel": False, "verified": False}
    assert score(gold, Outcome(wrong_reasons=["disagreed"])) == {
        "official_passed": True,
        "wrong_caught": True,
    }

    report = EvaluationReport[Inputs, Outcome, None](
        name="question_pipeline",
        cases=[
            case(made, Outcome(novel=True)),
            case(made, Outcome(novel=True, reasons=["ambiguous_stem"])),
            case(made, Outcome(novel=False)),
            case(gold, Outcome(wrong_reasons=["disagreed"])),  # right key passed, wrong caught
            case(gold, Outcome(wrong_reasons=[])),  # the wrong key slipped through
            case(gold, Outcome(reasons=["disagreed"], wrong_reasons=["disagreed"])),
        ],
    )
    ctx = ReportEvaluatorContext[Inputs, Outcome, None](
        name="t", report=report, experiment_metadata=None
    )
    totals = {r.title: r.value for r in Totals().evaluate(ctx)}  # type: ignore[union-attr]
    assert totals == {
        "novelty_pass_rate": 0.667,
        "verified_first_try": 0.333,
        "key_correctness": 0.667,  # 2 right keys passed, 1 wrong one slipped through
        "quarantine_precision": 0.667,  # 2 wrong keys caught, 1 right one rejected
    }
