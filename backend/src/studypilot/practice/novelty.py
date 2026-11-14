"""The novelty gate (ALGORITHMS.md 9, PRA-6): a generated question must not copy a worked example
or past exam, repeat a recent question's setup, or reword an existing question's numbers only."""

import hashlib
import re
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import timedelta
from enum import StrEnum
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.core.time import utc_now
from studypilot.materials import service as materials
from studypilot.practice.models import Question, QuestionTopic

SIMILAR = 0.85  # cosine similarity at which a question is too close
RECENT = timedelta(days=90)
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")


class Reason(StrEnum):
    numbers_only = "numbers_only"
    same_structure = "same_structure"
    too_similar = "too_similar"


def masked(text: str) -> str:
    """Numbers as #, whitespace collapsed, lowercase."""
    return " ".join(NUMBER.sub("#", text).lower().split())


def mask_hash(text: str) -> str:
    return hashlib.sha256(masked(text).encode()).hexdigest()


def signature_key(signature: str) -> str:
    """`givens:<types>|unknown:<what>|method:<technique>` lowercased, with each part's list and
    the parts sorted, so the same structure compares equal however it was written."""
    parts: list[str] = []
    for part in signature.lower().split("|"):
        name, sep, values = part.partition(":")
        items = {" ".join(v.split()) for v in values.split(",")} - {""}
        parts.append(f"{name.strip()}:{','.join(sorted(items))}" if sep else " ".join(name.split()))
    return "|".join(sorted(p for p in parts if p))


@dataclass(frozen=True)
class Neighbors:
    """What a new question is checked against, found in the database."""

    same_mask: str | None = None  # the stem of a question with the same masked text
    same_signature: str | None = None  # the stem of a recent question with the same signature
    nearest: tuple[str, float] | None = None  # the most similar example or recent question


@dataclass(frozen=True)
class GateResult:
    reasons: list[Reason] = field(default_factory=list[Reason])
    offending: str | None = None  # the setup the retry is told not to reuse
    similarity: float | None = None  # to the nearest example or recent question

    @property
    def passed(self) -> bool:
        return not self.reasons


def decide(found: Neighbors) -> GateResult:
    """Every failure reason, with the first one's example for the retry."""
    failures: list[tuple[Reason, str]] = []
    if found.same_mask is not None:
        failures.append((Reason.numbers_only, found.same_mask))
    if found.same_signature is not None:
        failures.append((Reason.same_structure, found.same_signature))
    similarity = found.nearest[1] if found.nearest else None
    if found.nearest and found.nearest[1] >= SIMILAR:
        failures.append((Reason.too_similar, found.nearest[0]))
    return GateResult([r for r, _ in failures], failures[0][1] if failures else None, similarity)


async def neighbors(
    db: AsyncSession,
    user_id: UUID,
    course_id: UUID,
    topic_ids: Collection[UUID],
    *,
    text_hash: str,
    signature: str,
    vector: list[float],
) -> Neighbors:
    """The masked text against every question of the user's; the signature and the embedding
    against the course's questions on these topics from the last 90 days, and the embedding
    against the course's worked examples and past exams.

    ponytail: until M-11 serves questions, recent questions stand in for "served in the last 90
    days"; M-11 adds the ones served recently but made earlier."""
    same_mask = await db.scalar(
        select(Question.item)
        .where(Question.user_id == user_id, Question.stem_mask_hash == text_hash)
        .limit(1)
    )
    on_topics = exists().where(
        QuestionTopic.question_id == Question.id, QuestionTopic.topic_id.in_(topic_ids)
    )
    recent = (
        Question.user_id == user_id,
        Question.course_id == course_id,
        Question.created_at >= utc_now() - RECENT,
        on_topics,
    )
    same_signature = await db.scalar(
        select(Question.item).where(*recent, Question.structural_signature == signature).limit(1)
    )
    # Exact, not through an index: a course has few recent questions.
    similarity = (1 - Question.embedding.cosine_distance(vector)).label("similarity")
    near_item = (
        await db.execute(
            select(Question.item, similarity).where(*recent).order_by(similarity.desc()).limit(1)
        )
    ).first()
    candidates: list[tuple[str, float]] = []
    if example := await materials.nearest_example(db, user_id, course_id, vector):
        candidates.append(example)
    if near_item is not None:
        candidates.append((near_item[0].stem_md, float(near_item[1])))
    return Neighbors(
        same_mask=same_mask.stem_md if same_mask else None,
        same_signature=same_signature.stem_md if same_signature else None,
        nearest=max(candidates, key=lambda c: c[1]) if candidates else None,
    )
