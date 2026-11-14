"""flashcard_maker's output (AI.md 6). The model cites passages by number, as note_writer does;
code maps the numbers to chunk IDs."""

from typing import Literal

from pydantic import BaseModel, Field


class FlashcardDraft(BaseModel):
    card_type: Literal["qa", "cloze"] = Field(
        description=(
            "qa: a question and its answer. cloze: one sentence from the passages with a key "
            "term replaced by ____, and the term."
        )
    )
    front_md: str = Field(
        description=(
            "The question, or the cloze sentence with ____. Markdown, math as LaTeX between $."
        )
    )
    back_md: str = Field(
        description="The answer in a few words or one or two sentences. For cloze, the term."
    )
    sources: list[int] = Field(
        default=[],
        description="The passages it comes from, at least one, by number: 3 for [C3].",
    )


class FlashcardBatch(BaseModel):
    """flashcard_maker's output. Code checks each card before it is saved."""

    cards: list[FlashcardDraft]
