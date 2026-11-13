"""retrieval eval: scoring, the label check and the committed cases (M-07)."""

import pytest
from pydantic_evals import Case

from evals import retrieval as suite
from evals.retrieval import ChunkRow, Inputs, Page, check_labels, score
from studypilot.materials.models import ChunkKind, MaterialKind, ParseMethod


def p(material: str, page: int | None) -> Page:
    return Page(material=material, page=page)


def test_recall_counts_any_gold_page_and_rr_the_first_one() -> None:
    gold = [p("Deck", 7), p("Rules", 10)]
    assert score(gold, [p("Deck", 1), p("Rules", 10), p("Deck", 7)]) == {"recall@8": 1, "rr": 0.5}
    assert score(gold, [p("Deck", 6), p("Rules", 7)]) == {"recall@8": 0, "rr": 0}
    assert score(gold, []) == {"recall@8": 0, "rr": 0}


def row(material: str, page: int | None, slide: int | None = None) -> ChunkRow:
    return ChunkRow(
        course="SOEN 6431",
        material=material,
        material_kind=MaterialKind.lecture,
        assignment_status=None,
        ordinal=0,
        kind=ChunkKind.content,
        text="",
        token_count=0,
        page_no=page,
        slide_no=slide,
        heading_path=[],
        parse_method=ParseMethod.docling,
    )


def test_a_label_for_a_page_missing_from_the_corpus_stops_the_run() -> None:
    def case(course: str, *gold: Page) -> Case[Inputs, list[Page], None]:
        return Case(name="q", inputs=Inputs(course=course, query="q"), expected_output=list(gold))

    rows = [row("Deck", None, slide=3), row("Outline", 2)]
    check_labels([case("SOEN 6431", p("Deck", 3), p("Outline", 2))], rows)
    for bad in (case("SOEN 6431", p("Deck", 4)), case("SOEN 6441", p("Outline", 2))):
        with pytest.raises(ValueError, match="not in the corpus"):
            check_labels([bad], rows)


def test_the_committed_cases_load() -> None:
    cases = suite.dataset().cases
    assert len(cases) == 50
    assert len({c.name for c in cases}) == 50
    assert all(c.expected_output for c in cases)
