"""style eval: scoring and the committed cases (M-08)."""

from evals import style
from evals.style import Written, score
from studypilot.materials.ai_schemas import NoteDraft, NoteParagraph
from studypilot.materials.models import NoteDetail


def test_the_raw_draft_and_the_checked_note_are_scored_apart() -> None:
    words = " ".join(["word"] * 200)
    draft = NoteDraft(
        paragraphs=[
            NoteParagraph(text_md=f"Debt — rework. {words}", sources=[1]),
            NoteParagraph(text_md=words, sources=[2]),
            NoteParagraph(text_md="Uncited.", sources=[]),
        ]
    )
    assert score(NoteDetail.short, Written(draft=draft, passages=2)) == {
        "raw_no_em_dash": False,
        "raw_within_limit": False,  # 404 words
        "all_cited": False,
        "no_em_dash": True,
        "within_limit": True,  # the second paragraph is cut
        "words": 404,
        "kept_words": 202,
    }


def test_the_committed_cases_load() -> None:
    cases = style.dataset().cases
    assert len(cases) == 8
    assert {c.inputs.detail for c in cases} == {NoteDetail.short, NoteDetail.long}
