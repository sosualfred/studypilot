"""flashcards eval: scoring and the cases it takes from the style suite (M-09)."""

from evals import flashcards
from evals.flashcards import Made, score
from studypilot.learning.ai_schemas import FlashcardBatch, FlashcardDraft


def test_the_raw_batch_and_the_kept_cards_are_scored() -> None:
    made = Made(
        batch=FlashcardBatch(
            cards=[
                FlashcardDraft(
                    card_type="qa", front_md="Debt?", back_md="Rework — later.", sources=[1]
                ),
                FlashcardDraft(card_type="cloze", front_md="No gap.", back_md="gap", sources=[2]),
                FlashcardDraft(card_type="qa", front_md="Uncited?", back_md="Yes.", sources=[]),
            ]
        ),
        passages=2,
    )
    assert score(made) == {
        "raw_no_em_dash": False,
        "all_cited": False,
        "cloze_gaps": False,
        "within_count": True,
        "drafted": 3,
        "kept": 1,
        "cloze": 1,
    }


def test_the_cases_are_the_style_suites_short_notes() -> None:
    assert len(flashcards.dataset().cases) == 6
