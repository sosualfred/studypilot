"""outline_extraction eval: matching and scoring, and the task on a fake model (M-02)."""

from datetime import date
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
import pytest
from pydantic_evals import Case

from evals import outline_extraction as suite
from evals.deadline_extraction import Course
from evals.outline_extraction import Component, Cutoff, Outline, Score, score
from studypilot.ai.testing import model_returning
from studypilot.core.refs import SourceRef
from studypilot.courses.agents import outline_extractor
from studypilot.courses.ai_schemas import OutlineExtraction
from studypilot.courses.schemas import ComponentDraft, ComponentKind


def c(name: str, weight: str, items: int = 1) -> Component:
    return Component(name=name, weight_pct=Decimal(weight), item_count=items)


SOEN6431 = Outline(
    components=[
        c("Assignments", "4", 4),
        c("Case studies", "6", 3),
        c("Report/Presentation", "10"),
        c("Midterm", "35"),
        c("Final exam", "45"),
    ]
)


def test_the_same_scheme_in_any_order_and_wording_scores_perfectly() -> None:
    found = Outline(
        components=[
            c("Final Exam", "45.00"),
            c("Mid-term exam", "35"),
            c("Assignments (4)", "4", 4),
            c("Case Studies", "6", 3),
            c("Report/Presentation", "10"),
        ]
    )
    assert score(SOEN6431, found) == Score(5, 5, 5, 5, 1, 1, 1)


def test_a_wrong_weight_is_not_found_and_breaks_the_sum() -> None:
    off = [*SOEN6431.components[:4], c("Final exam", "40")]
    s = score(SOEN6431, Outline(components=off))
    assert (s.found, s.weight_sum, s.metrics()["components_found"]) == (4, 0, 0.8)


def test_a_split_component_lowers_precision_but_keeps_the_sum() -> None:
    split = [
        *SOEN6431.components[:2],
        c("Report", "5"),
        c("Presentation", "5"),
        *SOEN6431.components[3:],
    ]
    s = score(SOEN6431, Outline(components=split))
    assert (s.found, s.predicted, s.weight_sum) == (4, 6, 1)


def test_a_renamed_component_with_its_weight_is_found_and_items_are_checked() -> None:
    renamed = [c("Homework", "4", 1), *SOEN6431.components[1:]]
    s = score(SOEN6431, Outline(components=renamed))
    assert (s.found, s.items) == (5, 4)


def test_cutoffs_must_match_and_none_must_stay_none() -> None:
    cut = [Cutoff(letter="A", min_pct=Decimal(85)), Cutoff(letter="B", min_pct=Decimal(70))]
    graded = SOEN6431.model_copy(update={"letter_cutoffs": cut})
    same = [Cutoff(letter="a ", min_pct=Decimal("85.0")), cut[1]]
    assert score(graded, graded.model_copy(update={"letter_cutoffs": same})).cutoffs == 1
    assert score(graded, SOEN6431).cutoffs == 0  # missed
    assert score(SOEN6431, graded).cutoffs == 0  # invented
    assert score(SOEN6431, SOEN6431.model_copy(update={"letter_cutoffs": []})).cutoffs == 1


def test_the_committed_cases_load() -> None:
    assert [case.name for case in suite.dataset().cases] == [
        "soen6431-fall-2026",
        "soen6461-fall-2026",
        "soen6441-fall-2026",
    ]


def one_page_pdf() -> bytes:
    document = pdfium.PdfDocument.new()
    document.new_page(612, 792)
    out = BytesIO()
    document.save(out)
    document.close()
    return out.getvalue()


async def test_the_task_runs_the_production_agent_and_a_failed_case_finds_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "outline.pdf").write_bytes(one_page_pdf())
    monkeypatch.setattr(suite, "DATA", tmp_path)
    inputs = suite.Inputs(
        file="outline.pdf", today=date(2026, 9, 8), course=Course(code="SOEN 6431")
    )
    cases = [
        Case(name="found", inputs=inputs, expected_output=SOEN6431),
        Case(
            name="missing file",
            inputs=inputs.model_copy(update={"file": "missing.pdf"}),
            expected_output=SOEN6431,
        ),
    ]
    found = OutlineExtraction(  # everything but the final exam, and no cutoffs
        components=[
            ComponentDraft(
                name=x.name,
                kind=ComponentKind.other,
                weight_pct=x.weight_pct,
                item_count=x.item_count,
                source=SourceRef(kind="pdf", page=3),
            )
            for x in SOEN6431.components[:4]
        ]
    )
    with outline_extractor.override(model=model_returning(found)):
        report = await suite.dataset(cases).evaluate(suite.extract, progress=False)
    assert [f.name for f in report.failures] == ["missing file"]
    assert report.cases[0].scores["components_found"].value == 0.8
    totals = {a.title: getattr(a, "value", None) for a in report.analyses}
    assert totals == {
        "components_found": 0.4,
        "component_precision": 1.0,
        "item_count": 1.0,
        "weight_sum": 0.0,
        "cutoffs": 0.5,
    }
