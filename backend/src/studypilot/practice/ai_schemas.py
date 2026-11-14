"""Practice agents' outputs (AI.md 6) and the checked forms code stores. Models cite passages by
number and name options by letter; code maps both, so no model copies a UUID or counts from 0."""

from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

Format = Literal["mcq", "multi", "tf", "short", "math"]  # M-10's formats (PRA-1)
Difficulty = Literal["recall", "apply", "analyze"]
IssueCode = Literal[
    "ambiguous_stem",
    "multiple_correct",
    "no_correct",
    "unsupported_by_source",
    "needs_missing_info",
    "convention_conflict",
    "trivial",
]
LETTERS = "ABCDEF"


def option_index(letter: str) -> int | None:
    """0 for A; None for anything that is not one letter."""
    letter = letter.strip().upper()
    return LETTERS.index(letter) if len(letter) == 1 and letter in LETTERS else None


class QuestionDraft(BaseModel):
    """question_generator's output: one question and its answer key."""

    format: Format = Field(description="The format the request asks for.")
    stem_md: str = Field(
        description="The question as the student sees it. Markdown, math as LaTeX between $."
    )
    options: list[str] = Field(
        default=[], description="mcq and multi only: the options in order, without letters."
    )
    correct: list[str] = Field(
        default=[],
        description="mcq: the correct option's letter, A for the first. multi: every correct one.",
    )
    answer_true: bool | None = Field(
        default=None, description="tf only: whether the statement is true."
    )
    numeric_answer: Decimal | None = Field(
        default=None, description="math, when the answer is a single number: that number."
    )
    reference_answer_md: str | None = Field(
        default=None, description="short, and math without a single number: a full-marks answer."
    )
    rubric: list[str] = Field(
        default=[], description="short only: the points a full answer makes, one each."
    )
    worked_steps: list[str] = Field(
        min_length=1, description="The solution, step by step, in the course's order and notation."
    )
    hints: list[str] = Field(
        min_length=3,
        max_length=3,
        description="Three hints, each giving more: a nudge, the concept, a first step.",
    )
    convention_check: list[str] = Field(
        default=[], description="Conventions the answer depends on, and ambiguities to check."
    )
    misconceptions: list[str] = Field(
        default=[], description="Short tags for the wrong paths the distractors stand for."
    )
    sources: list[int] = Field(
        description="The passages the question and answer rely on, by number: 3 for [C3]."
    )
    from_notes: bool = Field(
        default=False, description="True when the question or answer relies on the student's notes."
    )
    structural_signature: str = Field(
        description="givens:<kinds of data given>|unknown:<what is asked>|method:<technique>"
    )

    @model_validator(mode="after")
    def _answers_its_format(self) -> Self:
        """What the format needs, so a malformed draft goes back to the model with the reason."""
        problems: list[str] = []
        if not self.stem_md.strip():
            problems.append("stem_md is empty")
        if self.format in ("mcq", "multi"):
            options = [o.strip() for o in self.options]
            if not 2 <= len(options) <= len(LETTERS) or not all(options):
                problems.append(f"{self.format} needs 2 to {len(LETTERS)} non-empty options")
            elif len({o.lower() for o in options}) < len(options):
                problems.append("two options are the same")
            picked = [option_index(c) for c in self.correct]
            if any(i is None or i >= len(options) for i in picked):
                problems.append("correct holds a letter that names no option")
            elif self.format == "mcq" and len(set(picked)) != 1:
                problems.append("mcq needs exactly one correct letter")
            elif not picked:
                problems.append("multi needs at least one correct letter")
        elif self.format == "tf" and self.answer_true is None:
            problems.append("tf needs answer_true")
        elif self.format == "math" and self.numeric_answer is None and not self.reference_answer_md:
            problems.append("math needs numeric_answer or reference_answer_md")
        elif self.format == "short" and not (self.reference_answer_md and self.rubric):
            problems.append("short needs reference_answer_md and rubric")
        if problems:
            raise ValueError("; ".join(problems))
        return self


class BlindSolution(BaseModel):
    """blind_solver's answer to a question it sees without the key."""

    answer_options: list[str] = Field(
        default=[], description="mcq: the letter you choose. multi: every letter you choose."
    )
    answer_true: bool | None = Field(default=None, description="tf: whether the statement is true.")
    answer_numeric: Decimal | None = Field(
        default=None, description="math, when the answer is a single number: that number."
    )
    answer_md: str | None = Field(
        default=None, description="short, and math without a single number: your answer."
    )
    confidence: float = Field(ge=0, le=1, description="How sure you are, 0 to 1.")
    issues: list[IssueCode] = []
    notes: str | None = Field(default=None, description="Anything the check should know, briefly.")


class KeyCheck(BaseModel):
    """key_checker's verdict on a key, for the formats code cannot compare (short, and math
    without a single number)."""

    agrees: bool
    issues: list[IssueCode] = []
    explanation: str = Field(description="Two or three sentences: what you compared, and why.")


# Checked forms, stored in questions.item, answer_key and verification


class QuestionItem(BaseModel):
    """What a student sees."""

    stem_md: str
    options: list[str] | None = None  # mcq, multi
    points: Decimal = Decimal(1)


class RubricPoint(BaseModel):
    id: str  # R1, R2, ...
    description: str
    points: Decimal  # the item's points split evenly; code sets them, not the model


class AnswerKey(BaseModel):
    """Never sent before the rules allow (ALGORITHMS.md 10)."""

    correct_options: list[int] | None = None  # mcq, multi; 0-based
    tf_answer: bool | None = None
    numeric_answer: Decimal | None = None
    reference_answer_md: str | None = None
    rubric_points: list[RubricPoint] = []
    worked_steps: list[str]
    hints: list[str]  # L1, L2, L3
    convention_check: list[str] = []
    misconceptions: list[str] = []


class VerificationRecord(BaseModel):
    """How the stored question was checked (AI.md 6): its blind solution, the comparison or the
    key check, the gate's nearest similarity, the models, and why earlier drafts were dropped."""

    solution: BlindSolution
    method: Literal["deterministic", "key_checker"]
    key_check: KeyCheck | None = None
    reason_codes: list[str] = []  # empty when it passed; else why it is quarantined
    similarity: float | None = None  # to the nearest worked example, past exam or recent item
    models: dict[str, str]  # agent name to registry model key
    earlier: list[list[str]] = []  # each dropped draft's reasons, in order
