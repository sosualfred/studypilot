"""Generated flashcards (M-09, AI.md 5, PRD MAT-9). Retrieval runs when the user asks, in the API
process, as for notes. flashcard_maker then runs in a workflow (consumers.py) and cites the
passages by number; code maps the numbers back to chunk IDs, so a card only ever cites a passage
it was given."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.ai.guardrails import plain_dashes
from studypilot.auth import service as auth
from studypilot.auth.schemas import StyleSettings
from studypilot.capture.inputs import untrusted
from studypilot.core.db import transaction
from studypilot.core.errors import Conflict, NotFound
from studypilot.courses import service as courses
from studypilot.courses.service import TopicBrief
from studypilot.events import emit, new_event
from studypilot.learning import service
from studypilot.learning.ai_schemas import FlashcardBatch
from studypilot.learning.events import CardsCreated, CardsFailed, CardsRequested
from studypilot.learning.models import CardRequest, CardRequestStatus, CardType, Flashcard
from studypilot.materials import service as materials

COUNT = 10  # cards per request
PASSAGES = 12  # as for short notes (AI.md 7.4)
KNOWN = 100  # the topic's newest card fronts, listed so new cards do not repeat them
BLANK = "___"  # a cloze front's gap, "____" as the prompt asks


@dataclass(frozen=True)
class CheckedCard:
    card_type: CardType
    front_md: str
    back_md: str
    chunk_ids: list[UUID]  # never empty


# Prompt and output (pure)


def _key(front: str) -> str:
    return " ".join(front.lower().split())


def card_prompt(
    topic: TopicBrief, count: int, style: StyleSettings, known: Sequence[str], passages: str
) -> str:
    """The topic, how many cards and the user's style, the cards the topic has, then the
    numbered passages."""
    lines = [f"Topic: {topic.name}" + (f" (week {topic.week})" if topic.week else "")]
    if topic.description:
        lines.append(f"Description: {topic.description}")
    lines += [f"Objective: {o}" for o in topic.objectives]
    lines += ["", "Request", f"Make up to {count} cards."]
    rules = [
        "Plain, direct wording, with no filler." if style.concise else "",
        "No em dashes (—). Use commas, colons or full stops." if style.avoid_em_dashes else "",
    ]
    if any(rules):
        lines += ["", "Style", *filter(None, rules)]
    parts = ["\n".join(lines)]
    if known:
        fronts = "\n".join(f"- {front}" for front in known)
        parts.append("Cards the student already has\n" + untrusted("flashcards", fronts))
    return "\n\n".join([*parts, passages])


def checked(
    batch: FlashcardBatch,
    chunk_ids: Sequence[UUID],
    known: Collection[str],
    *,
    limit: int,
    avoid_em_dashes: bool,
) -> list[CheckedCard]:
    """A card stays when both sides have text, it cites passages and every one it cites was
    given, a cloze front has its gap, and no card of the topic or the batch has its front.
    The numbers become chunk IDs. Em dashes go when the style says so; at most `limit` stay."""
    seen = {_key(f) for f in known}
    kept: list[CheckedCard] = []
    for c in batch.cards:
        front, back = c.front_md.strip(), c.back_md.strip()
        if avoid_em_dashes:
            front, back = plain_dashes(front), plain_dashes(back)
        if not front or not back or not c.sources:
            continue
        if not all(1 <= n <= len(chunk_ids) for n in c.sources):
            continue
        if (c.card_type == CardType.cloze and BLANK not in front) or _key(front) in seen:
            continue
        seen.add(_key(front))
        cited = list(dict.fromkeys(chunk_ids[n - 1] for n in c.sources))
        kept.append(CheckedCard(CardType(c.card_type), front, back, cited))
        if len(kept) == limit:
            break
    return kept


# The API


async def request_cards(db: AsyncSession, user_id: UUID, topic_id: UUID) -> CardRequest:
    """Retrieve the topic's passages, then save the request and emit CardsRequested. 404 for a
    topic that is not the user's; 409 when none of the course's indexed materials covers it."""
    async with db.begin():
        course_id, _, hits = await materials.topic_passages(db, user_id, topic_id, PASSAGES)
        if not hits:
            raise Conflict("Cards are made from your materials, and none covers this topic yet.")
        row = CardRequest(
            user_id=user_id,
            course_id=course_id,
            topic_id=topic_id,
            status=CardRequestStatus.making,
            count=COUNT,
            chunk_ids=[h.chunk_id for h in hits],
        )
        db.add(row)
        await db.flush()
        event = CardsRequested(
            request_id=row.id, course_id=course_id, topic_id=topic_id, count=COUNT
        )
        await emit(db, new_event(event, aggregate_id=topic_id, user_id=user_id))
    return row


# The workflow's database work (consumers.py)


@dataclass(frozen=True)
class CardsJob:
    """A request with all its prompt needs. A DBOS step output, so a replay builds the same
    prompt."""

    request_id: UUID
    user_id: UUID
    course_id: UUID
    topic_id: UUID
    count: int
    topic: TopicBrief
    style: StyleSettings
    chunk_ids: list[UUID]
    known: list[str]  # the topic's card fronts, newest first
    passages: str  # numbered, as the prompt shows them


async def claim(request_id: UUID, user_id: UUID) -> CardsJob | None:
    """None once the request is handled. A request whose course was archived since fails."""
    async with transaction() as db:
        row = await db.scalar(
            select(CardRequest).where(CardRequest.id == request_id, CardRequest.user_id == user_id)
        )
        if row is None or row.status != CardRequestStatus.making:
            return None
        try:
            _, topic = await courses.topic_brief(db, user_id, row.topic_id)
        except NotFound:
            row.status, row.error_code = CardRequestStatus.failed, "error"
            return None
        style = await auth.style_settings(db, user_id)
        known = await db.scalars(
            select(Flashcard.front_md)
            .where(Flashcard.user_id == user_id, Flashcard.topic_id == row.topic_id)
            .order_by(Flashcard.created_at.desc())
            .limit(KNOWN)
        )
        known = list(known)
    passages = await materials.numbered_passages(user_id, row.chunk_ids)
    return CardsJob(
        row.id,
        user_id,
        row.course_id,
        row.topic_id,
        row.count,
        topic,
        style,
        list(row.chunk_ids),
        known,
        passages,
    )


async def save(job: CardsJob, batch: FlashcardBatch) -> int:
    """Check the cards, store them with their first FSRS state and emit CardsCreated; returns
    the cards kept. A batch with none left fails as invalid output."""
    kept = checked(
        batch,
        job.chunk_ids,
        job.known,
        limit=job.count,
        avoid_em_dashes=job.style.avoid_em_dashes,
    )
    if not kept:
        await fail(job, "invalid_output")
        return 0
    async with transaction() as db:
        # Locked against deletion until commit, so the cards can reference it.
        if not await courses.lock_topics(db, job.user_id, [job.topic_id]):
            return 0  # deleted, and the request with it
        row = await db.get(CardRequest, job.request_id)
        if row is None:
            return 0
        made = [
            service.new_card(
                job.user_id,
                job.course_id,
                job.topic_id,
                c.card_type,
                c.front_md,
                c.back_md,
                c.chunk_ids,
            )
            for c in kept
        ]
        db.add_all(made)
        row.status = CardRequestStatus.ready
        event = CardsCreated(
            card_ids=[c.id for c in made],
            topic_id=job.topic_id,
            course_id=job.course_id,
            request_id=row.id,
        )
        await emit(db, new_event(event, aggregate_id=job.topic_id, user_id=job.user_id))
    return len(made)


async def fail(job: CardsJob, reason: str) -> None:
    async with transaction() as db:
        row = await db.get(CardRequest, job.request_id)
        if row is None:
            return
        row.status, row.error_code = CardRequestStatus.failed, reason
        event = CardsFailed(
            request_id=row.id,
            topic_id=job.topic_id,
            course_id=job.course_id,
            reason_code=reason,
        )
        await emit(db, new_event(event, aggregate_id=job.topic_id, user_id=job.user_id))
