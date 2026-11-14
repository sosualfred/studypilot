"""Topic notes (M-08, AI.md 7.4, PRD MAT-7). Retrieval runs when the user asks, in the API
process, which already loads the query embedder for search. note_writer then runs in a workflow
(consumers.py) and cites the passages by number ([C3]); code maps the numbers back to chunk IDs,
so a note only ever cites a passage it was given."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.auth import service as auth
from studypilot.auth.schemas import StyleSettings
from studypilot.capture.inputs import untrusted
from studypilot.core.db import transaction
from studypilot.core.errors import Conflict, NotFound
from studypilot.courses import service as courses
from studypilot.courses.service import TopicBrief
from studypilot.events import emit, new_event
from studypilot.materials import service, tagging
from studypilot.materials.ai_schemas import CheckedParagraph, NoteBody, NoteDraft
from studypilot.materials.events import NotesFailed, NotesGenerated, NotesRequested
from studypilot.materials.models import Chunk, Material, Note, NoteDetail, NoteStatus
from studypilot.materials.schemas import Citation, NoteOut, TopicNotesOut
from studypilot.materials.tagging import ChunkText

WORDS = {NoteDetail.short: 250, NoteDetail.long: 600}  # PRD MAT-7: 250 or fewer by default
PASSAGES = {NoteDetail.short: 12, NoteDetail.long: 20}  # AI.md 7.4 retrieves 12
LENGTH = {
    NoteDetail.short: "At most 250 words in all, in 2 to 4 paragraphs. Aim for about 200.",
    NoteDetail.long: (
        "At most 600 words in all, in 4 to 8 paragraphs. Aim for about 500. Go further than a "
        "summary: explain each idea, how the ideas connect, and work through the passages' "
        "examples."
    ),
}
DASH = re.compile(r"\s*\u2014\s*|\s+\u2013\s+")  # an em dash, or a spaced en dash used as one


# Prompt and output (pure)


def words(text: str) -> int:
    return len(text.split())


def plain_dashes(text: str) -> str:
    """Em dashes as commas (`user_settings.style.avoid_em_dashes`, AI.md 10)."""
    return DASH.sub(", ", text)


def query(topic: TopicBrief) -> str:
    """What retrieval looks for: the topic's name, description and objectives."""
    return "\n".join([topic.name, *filter(None, [topic.description]), *topic.objectives])


def note_prompt(
    topic: TopicBrief, detail: NoteDetail, style: StyleSettings, passages: Sequence[ChunkText]
) -> str:
    """The topic, the length and the user's style, then the passages as numbered data."""
    lines = [f"Topic: {topic.name}" + (f" (week {topic.week})" if topic.week else "")]
    if topic.description:
        lines.append(f"Description: {topic.description}")
    lines += [f"Objective: {o}" for o in topic.objectives]
    lines += ["", "Length", LENGTH[detail]]
    rules = [
        "Plain, direct sentences, with no filler." if style.concise else "",
        "No em dashes (—). Use commas, colons or full stops." if style.avoid_em_dashes else "",
    ]
    if any(rules):
        lines += ["", "Style", *filter(None, rules)]
    body = "\n\n".join(
        f"[C{i}] {tagging.location(c)}\n{c.text[: tagging.CHUNK_CHARS]}"
        for i, c in enumerate(passages, start=1)
    )
    return "\n".join(lines) + "\n\n" + untrusted("course_material", body)


def checked(
    draft: NoteDraft, chunk_ids: Sequence[UUID], *, limit: int, avoid_em_dashes: bool
) -> NoteBody:
    """The citation check (AI.md 7.4): a paragraph stays only when it cites passages and every
    one it cites was given; the numbers become chunk IDs. Em dashes go when the style says so,
    and whole paragraphs stay while the note is within `limit` words."""
    kept: list[CheckedParagraph] = []
    total = 0
    for p in draft.paragraphs:
        text = p.text_md.strip()
        if not text or not p.sources or not all(1 <= n <= len(chunk_ids) for n in p.sources):
            continue
        if avoid_em_dashes:
            text = plain_dashes(text)
        total += words(text)
        # ponytail: a first paragraph over the limit stays whole; the style eval counts overruns.
        if kept and total > limit:
            break
        cited = list(dict.fromkeys(chunk_ids[n - 1] for n in p.sources))
        kept.append(CheckedParagraph(text_md=text, chunk_ids=cited))
    return NoteBody(paragraphs=kept)


# The API


def note_out(row: Note) -> NoteOut:
    return NoteOut(
        id=row.id,
        topic_id=row.topic_id,
        detail=row.detail,
        status=row.status,
        error_code=row.error_code,
        paragraphs=row.body.paragraphs if row.body else [],
        created_at=row.created_at,
    )


async def request_notes(
    db: AsyncSession, user_id: UUID, topic_id: UUID, detail: NoteDetail
) -> Note:
    """Retrieve the topic's passages, then save the request and emit NotesRequested. Only
    passages tagged with the topic, active assignments left out. 404 for a topic that is not the
    user's; 409 when none of the course's indexed materials covers it."""
    async with db.begin():
        course_id, topic = await courses.topic_brief(db, user_id, topic_id)
        hits = await service.retrieve(
            db,
            user_id,
            course_id,
            query(topic),
            topic_ids=[topic_id],
            exclude_active_assignments=True,
            limit=PASSAGES[detail],
        )
        if not hits:
            raise Conflict("Notes are written from your materials, and none covers this topic yet.")
        row = Note(
            user_id=user_id,
            course_id=course_id,
            topic_id=topic_id,
            detail=detail,
            status=NoteStatus.writing,
            chunk_ids=[h.chunk_id for h in hits],
        )
        db.add(row)
        await db.flush()
        event = NotesRequested(request_id=row.id, topic_id=topic_id, course_id=course_id)
        await emit(db, new_event(event, aggregate_id=topic_id, user_id=user_id))
    return row


async def topic_notes(db: AsyncSession, user_id: UUID, topic_id: UUID) -> TopicNotesOut:
    """Per detail, the newest request and the newest ready note, newest first, with every passage
    they cite. 404 for a topic that is not the user's."""
    await courses.topic_brief(db, user_id, topic_id)
    rows = list(
        await db.scalars(
            select(Note)
            .where(Note.user_id == user_id, Note.topic_id == topic_id)
            .order_by(Note.created_at.desc(), Note.id.desc())
        )
    )
    shown: list[Note] = []
    for detail in NoteDetail:
        mine = [r for r in rows if r.detail == detail]
        ready = next((r for r in mine if r.status == NoteStatus.ready), None)
        shown += mine[:1] + ([ready] if ready and ready is not mine[0] else [])
    shown.sort(key=lambda r: (r.created_at, r.id), reverse=True)
    cited = {c for r in shown if r.body for p in r.body.paragraphs for c in p.chunk_ids}
    found = await db.execute(
        select(
            Chunk.id.label("chunk_id"),
            Chunk.material_id,
            Material.title.label("material_title"),
            Material.mime,
            Chunk.page_no,
            Chunk.slide_no,
            Chunk.heading_path,
            Chunk.bbox,
            Chunk.text,
        )
        .join(Material, Material.id == Chunk.material_id)
        .where(Chunk.user_id == user_id, Chunk.id.in_(cited))
        .order_by(Material.created_at, Chunk.ordinal)
    )
    return TopicNotesOut(
        notes=[note_out(r) for r in shown],
        citations=[Citation.model_validate(dict(r)) for r in found.mappings()],
    )


# The workflow's database work (consumers.py)


@dataclass(frozen=True)
class NotesJob:
    """A request with all its prompt needs. A DBOS step output, so a replay builds the same
    prompt."""

    note_id: UUID
    user_id: UUID
    course_id: UUID
    topic_id: UUID
    detail: NoteDetail
    topic: TopicBrief
    style: StyleSettings
    chunk_ids: list[UUID]
    passages: list[ChunkText]


async def claim(note_id: UUID, user_id: UUID) -> NotesJob | None:
    """None once the request is handled. A request whose course was archived since fails."""
    async with transaction() as db:
        row = await db.scalar(select(Note).where(Note.id == note_id, Note.user_id == user_id))
        if row is None or row.status != NoteStatus.writing:
            return None
        try:
            _, topic = await courses.topic_brief(db, user_id, row.topic_id)
        except NotFound:
            row.status, row.error_code = NoteStatus.failed, "error"
            return None
        style = await auth.style_settings(db, user_id)
    passages = await tagging.chunk_texts(user_id, row.chunk_ids)
    return NotesJob(
        row.id,
        user_id,
        row.course_id,
        row.topic_id,
        row.detail,
        topic,
        style,
        list(row.chunk_ids),
        passages,
    )


async def save(job: NotesJob, draft: NoteDraft) -> int:
    """Check the draft, store it and emit NotesGenerated; returns the paragraphs kept. A draft
    with none left fails as invalid output."""
    body = checked(
        draft, job.chunk_ids, limit=WORDS[job.detail], avoid_em_dashes=job.style.avoid_em_dashes
    )
    if not body.paragraphs:
        await fail(job, "invalid_output")
        return 0
    async with transaction() as db:
        row = await db.get(Note, job.note_id)
        if row is None:  # its topic was deleted
            return 0
        row.status, row.body = NoteStatus.ready, body
        event = NotesGenerated(note_id=row.id, topic_id=job.topic_id, course_id=job.course_id)
        await emit(db, new_event(event, aggregate_id=job.topic_id, user_id=job.user_id))
    return len(body.paragraphs)


async def fail(job: NotesJob, reason: str) -> None:
    async with transaction() as db:
        row = await db.get(Note, job.note_id)
        if row is None:
            return
        row.status, row.error_code = NoteStatus.failed, reason
        event = NotesFailed(
            note_id=row.id, topic_id=job.topic_id, course_id=job.course_id, reason_code=reason
        )
        await emit(db, new_event(event, aggregate_id=job.topic_id, user_id=job.user_id))
