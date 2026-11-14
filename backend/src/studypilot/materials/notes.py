"""Notes (M-08, M-25; AI.md 7.4, PRD MAT-7). Each course has one notes doc that the student edits
(`course_notes`, Tiptap's JSON), and drafts to add to it. A draft's retrieval runs when the user
asks, in the API process, which already loads the query embedder for search. note_writer then
runs in a workflow (consumers.py) on the topic's passages, what the student gave it and web
search. It cites passages by number ([C3]) and pages by URL. Code maps the numbers back to chunk
IDs and keeps a URL only when the run searched or fetched it, so a draft only ever cites what it
was given or read. A draft never changes the doc: the student inserts it or not."""

from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.ai.guardrails import no_cite_marks, plain_dashes
from studypilot.ai.run import page_key
from studypilot.auth import service as auth
from studypilot.auth.schemas import StyleSettings
from studypilot.capture.inputs import untrusted
from studypilot.core.db import transaction
from studypilot.core.errors import NotFound, VersionConflict
from studypilot.core.time import utc_now
from studypilot.courses import service as courses
from studypilot.courses.service import TopicBrief
from studypilot.events import emit, new_event
from studypilot.materials import service, tagging
from studypilot.materials.ai_schemas import (
    CheckedParagraph,
    NoteAsk,
    NoteBody,
    NoteDraft,
    WebLink,
)
from studypilot.materials.events import NotesFailed, NotesGenerated, NotesRequested
from studypilot.materials.models import CourseNotes, Note, NoteDetail, NoteStatus
from studypilot.materials.schemas import (
    CourseNotesIn,
    CourseNotesOut,
    CourseNotesSaved,
    NoteOut,
    NoteSeed,
    NoteWithCitationsOut,
    TopicNotesOut,
)
from studypilot.materials.tagging import ChunkText

WORDS = {NoteDetail.short: 250, NoteDetail.long: 600}  # PRD MAT-7: 250 or fewer by default
PASSAGES = {NoteDetail.short: 12, NoteDetail.long: 20}  # AI.md 7.4 retrieves 12
LENGTH = {
    NoteDetail.short: "At most 250 words in all, in 2 to 4 paragraphs. Aim for about 200.",
    NoteDetail.long: (
        "At most 600 words in all, in 4 to 8 paragraphs. Aim for about 500. Go further than a "
        "summary: explain each idea, how the ideas connect, and work through examples."
    ),
}
NO_PASSAGES = "No passage of the course's materials covers this topic yet."
SHORT_THEN_LONG = (NoteDetail.short, NoteDetail.long)


# Prompt and output (pure)


def words(text: str) -> int:
    return len(text.split())


def has_own(ask: NoteAsk | None) -> bool:
    """Whether the student gave the draft content of their own to draw on."""
    return ask is not None and any([ask.section, ask.selection, ask.own_content])


def note_prompt(
    topic: TopicBrief,
    detail: NoteDetail,
    style: StyleSettings,
    passages: Sequence[ChunkText],
    ask: NoteAsk | None = None,
) -> str:
    """The topic, the length, the user's style and the request, then the data: the passages,
    numbered, and what the student gave, each as an untrusted block."""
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
    lines += ["", "Request", (ask and ask.instruction) or "Write the notes for this topic."]
    blocks = [tagging.passage_block(passages) if passages else NO_PASSAGES]
    if ask and ask.section:
        blocks.append(
            "The student's notes on this topic so far:\n" + untrusted("student_notes", ask.section)
        )
    if ask and ask.selection:
        blocks.append(
            "The text the student selected:\n" + untrusted("student_selection", ask.selection)
        )
    if ask and ask.own_content:
        blocks.append(
            "Content the student gave you:\n" + untrusted("student_content", ask.own_content)
        )
    return "\n".join(lines) + "\n\n" + "\n\n".join(blocks)


def checked(
    draft: NoteDraft,
    chunk_ids: Sequence[UUID],
    pages: Mapping[str, str],
    *,
    own: bool,
    limit: int,
    avoid_em_dashes: bool,
) -> NoteBody:
    """The citation check (AI.md 7.4). A paragraph stays when it cites something and all it
    cites was given or read: passage numbers it was given, pages its run searched or fetched
    (`pages`, from `ai.run.web_pages`), and the student's content when there was some (`own`).
    The numbers become chunk IDs. Citation marks in the text go (`no_cite_marks`), em dashes go
    when the style says so, and whole paragraphs stay while the note is within `limit` words."""
    kept: list[CheckedParagraph] = []
    total = 0
    for p in draft.paragraphs:
        text = no_cite_marks(p.text_md).strip()
        from_student = p.from_student and own
        if (
            not text
            or not (p.sources or p.links or from_student)
            or not all(1 <= n <= len(chunk_ids) for n in p.sources)
            or not all(page_key(url) in pages for url in p.links)
        ):
            continue
        if avoid_em_dashes:
            text = plain_dashes(text)
        total += words(text)
        # ponytail: a first paragraph over the limit stays whole; the style eval counts overruns.
        if kept and total > limit:
            break
        links: dict[str, WebLink] = {}
        for url in p.links:
            links.setdefault(page_key(url), WebLink(url=url.strip(), title=pages[page_key(url)]))
        kept.append(
            CheckedParagraph(
                text_md=text,
                chunk_ids=list(dict.fromkeys(chunk_ids[n - 1] for n in p.sources)),
                links=list(links.values()),
                from_student=from_student,
            )
        )
    return NoteBody(paragraphs=kept)


def doc_chunk_ids(doc: Mapping[str, Any]) -> set[UUID]:
    """The passages a doc's citation chips point to: `citation` nodes of kind `chunk`."""
    found: set[UUID] = set()
    stack: list[object] = [doc]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        node = cast(dict[str, Any], node)
        attrs = node.get("attrs")
        if node.get("type") == "citation" and isinstance(attrs, dict):
            attrs = cast(dict[str, Any], attrs)
            if attrs.get("kind") == "chunk":
                with suppress(ValueError):  # a chip the student pasted from elsewhere
                    found.add(UUID(str(attrs.get("ref"))))
        content = node.get("content")
        if isinstance(content, list):
            stack.extend(cast(list[object], content))
    return found


# The API: drafts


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


def _cited(rows: Sequence[Note]) -> set[UUID]:
    return {c for r in rows if r.body for p in r.body.paragraphs for c in p.chunk_ids}


async def request_notes(
    db: AsyncSession,
    user_id: UUID,
    topic_id: UUID,
    detail: NoteDetail,
    ask: NoteAsk | None = None,
) -> Note:
    """Retrieve the topic's passages, then save the request and emit NotesRequested. Only
    passages tagged with the topic, active assignments left out; what the student asked is part
    of the query. A topic no material covers yet is drafted from the web and the student's
    content. 404 for a topic that is not the user's."""
    ask = ask if ask and ask.model_dump(exclude_none=True) else None
    async with db.begin():
        course_id, _, hits = await service.topic_passages(
            db, user_id, topic_id, PASSAGES[detail], also=ask and ask.instruction
        )
        row = Note(
            user_id=user_id,
            course_id=course_id,
            topic_id=topic_id,
            detail=detail,
            status=NoteStatus.writing,
            chunk_ids=[h.chunk_id for h in hits],
            ask=ask,
        )
        db.add(row)
        await db.flush()
        event = NotesRequested(request_id=row.id, topic_id=topic_id, course_id=course_id)
        await emit(db, new_event(event, aggregate_id=topic_id, user_id=user_id))
    return row


async def get_note(db: AsyncSession, user_id: UUID, note_id: UUID) -> NoteWithCitationsOut:
    """A draft or a topic note, with the passages it cites. 404 for another user's, or one whose
    course is archived."""
    row = await db.scalar(select(Note).where(Note.id == note_id, Note.user_id == user_id))
    if row is None:
        raise NotFound("Note not found.")
    await courses.topic_brief(db, user_id, row.topic_id)
    citations = await service.citations(db, user_id, _cited([row]))
    return NoteWithCitationsOut(note=note_out(row), citations=citations)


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
    return TopicNotesOut(
        notes=[note_out(r) for r in shown],
        citations=await service.citations(db, user_id, _cited(shown)),
    )


# The API: the doc


async def _doc(
    db: AsyncSession, user_id: UUID, course_id: UUID, *, lock: bool = False
) -> CourseNotes | None:
    query = select(CourseNotes).where(
        CourseNotes.user_id == user_id, CourseNotes.course_id == course_id
    )
    return await db.scalar(query.with_for_update() if lock else query)


async def _seed(db: AsyncSession, user_id: UUID, course_id: UUID) -> list[NoteSeed]:
    """Each topic in display order with its newest ready topic note, the long one if any: what a
    new doc starts from. Drafts made from a doc are left out; the student may not have kept
    them."""
    rows = await db.scalars(
        select(Note)
        .where(
            Note.user_id == user_id,
            Note.course_id == course_id,
            Note.status == NoteStatus.ready,
        )
        .order_by(Note.created_at.desc(), Note.id.desc())
    )
    best: dict[UUID, Note] = {}
    for r in rows:  # newest first, so an older long note replaces a newer short one
        held = best.get(r.topic_id)
        if r.ask is None and (held is None or (held.detail, r.detail) == SHORT_THEN_LONG):
            best[r.topic_id] = r

    def paragraphs(note: Note | None) -> list[CheckedParagraph]:
        # Notes from before M-25 can repeat passage numbers in the text.
        found = note.body.paragraphs if note and note.body else []
        return [p.model_copy(update={"text_md": no_cite_marks(p.text_md)}) for p in found]

    return [
        NoteSeed(topic_id=t.id, name=t.name, week=t.week, paragraphs=paragraphs(best.get(t.id)))
        for t in await courses.topic_briefs(db, user_id, course_id)
    ]


async def course_notes(db: AsyncSession, user_id: UUID, course_id: UUID) -> CourseNotesOut:
    """The course's doc with the passages it cites; before its first save, the seed to start it
    from. 404 for a course that is not the user's."""
    async with db.begin():
        await courses.get_course(db, user_id, course_id)
        row = await _doc(db, user_id, course_id)
        if row is not None:
            cited = doc_chunk_ids(row.doc)
            return CourseNotesOut(
                doc=row.doc,
                version=row.version,
                updated_at=row.updated_at,
                seed=[],
                citations=await service.citations(db, user_id, cited),
            )
        seed = await _seed(db, user_id, course_id)
        cited = {c for s in seed for p in s.paragraphs for c in p.chunk_ids}
        return CourseNotesOut(
            doc=None,
            version=0,
            updated_at=None,
            seed=seed,
            citations=await service.citations(db, user_id, cited),
        )


STALE = "These notes changed in another tab or on another device. Reload to get the latest."


async def save_course_notes(
    db: AsyncSession, user_id: UUID, course_id: UUID, data: CourseNotesIn
) -> CourseNotesSaved:
    """Replace the doc, if the edits started from its current version (0 for a new doc). A
    stale version gets 409 `version_conflict`, so one tab never overwrites another's edits.
    No event: no other module reacts to the doc."""
    now = utc_now()
    try:
        async with db.begin():
            await courses.get_course(db, user_id, course_id)
            row = await _doc(db, user_id, course_id, lock=True)
            if (row.version if row else 0) != data.version:
                raise VersionConflict(STALE)
            if row is None:
                row = CourseNotes(
                    user_id=user_id, course_id=course_id, doc=data.doc, version=1, updated_at=now
                )
                db.add(row)
            else:
                row.doc, row.version, row.updated_at = data.doc, row.version + 1, now
            await db.flush()
    except IntegrityError as e:  # another tab created the doc first
        raise VersionConflict(STALE) from e
    return CourseNotesSaved(version=row.version, updated_at=now)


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
    ask: NoteAsk | None = None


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
        row.ask,
    )


async def save(job: NotesJob, draft: NoteDraft, pages: Mapping[str, str]) -> int:
    """Check the draft against what it was given and the pages it read, store it and emit
    NotesGenerated; returns the paragraphs kept. A draft with none left fails as invalid
    output."""
    body = checked(
        draft,
        job.chunk_ids,
        pages,
        own=has_own(job.ask),
        limit=WORDS[job.detail],
        avoid_em_dashes=job.style.avoid_em_dashes,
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
