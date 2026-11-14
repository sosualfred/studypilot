"""Topic tagging (M-06, AI.md 7.3, INTEGRATIONS.md 6): prompts for topic_tagger and
topic_proposer, and their output as rows. The models see short keys (T1, C1); code maps them
back, so a tag only ever names a topic of the course and a chunk of the batch.

The workflows that run the tagger are in consumers.py."""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import batched, groupby
from uuid import UUID

from sqlalchemy import ColumnElement, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.capture.inputs import untrusted
from studypilot.core.db import transaction
from studypilot.core.errors import NotFound
from studypilot.courses import service as courses
from studypilot.courses.service import TopicBrief
from studypilot.events import emit, new_event
from studypilot.materials.ai_schemas import ChunkTagBatch, ProposedTopic, TopicProposal
from studypilot.materials.events import ChunksTagged
from studypilot.materials.models import Chunk, ChunkTopic, Material, MaterialStatus

BATCH = 20  # chunks per topic_tagger run (AI.md 7.3)
MAX_TOPICS_PER_CHUNK = 3
SCORES = {"main": 1.0, "partial": 0.5}
# ponytail: chunks stay under 500 tokens except whole code blocks; past this a chunk is cut
# for tagging only.
CHUNK_CHARS = 3000
# ponytail: the proposer reads at most this many heading lines; a course with more gets
# suggestions from its first materials.
OUTLINE_LINES = 400
MAX_SUGGESTIONS = 30


@dataclass(frozen=True)
class Tag:
    chunk_id: UUID
    topic_id: UUID
    score: float


@dataclass(frozen=True)
class ChunkText:
    material: str  # its title
    page_no: int | None
    slide_no: int | None
    heading_path: list[str]
    text: str


@dataclass(frozen=True)
class TagJob:
    """Chunks to tag against topics; small enough to be a DBOS step output."""

    user_id: UUID
    course_id: UUID
    topics: list[TopicBrief]
    chunks: list[tuple[UUID, UUID]]  # (chunk, material), material by material in reading order


# Prompts and outputs (pure)


def location(c: ChunkText) -> str:
    """Where a chunk is: `material · slide 4 · heading path`."""
    where = f"slide {c.slide_no}" if c.slide_no else f"page {c.page_no}" if c.page_no else ""
    return " · ".join(filter(None, [c.material, where, " > ".join(c.heading_path)]))


def passage_block(passages: Sequence[ChunkText]) -> str:
    """Passages as numbered data for a prompt, `[C1] material · slide 4 · heading path` then the
    text, so a model cites them by number."""
    body = "\n\n".join(
        f"[C{i}] {location(c)}\n{c.text[:CHUNK_CHARS]}" for i, c in enumerate(passages, start=1)
    )
    return untrusted("course_material", body)


def topic_list(topics: Sequence[TopicBrief]) -> str:
    lines: list[str] = []
    for i, t in enumerate(topics, start=1):
        line = f"T{i}: {t.name}" + (f" (week {t.week})" if t.week else "") + "."
        if t.description:
            line += f" {t.description}"
        if t.objectives:
            line += f" Objectives: {'; '.join(t.objectives)}."
        lines.append(line)
    return "\n".join(lines)


def tag_prompt(topics: Sequence[TopicBrief], chunks: Sequence[ChunkText]) -> str:
    body = "\n\n".join(
        f"[C{i}] {location(c)}\n{c.text[:CHUNK_CHARS]}" for i, c in enumerate(chunks, start=1)
    )
    return f"Topics\n{topic_list(topics)}\n\n{untrusted('course_material', body)}"


def tags_from(
    output: ChunkTagBatch, topics: Sequence[TopicBrief], chunk_ids: Sequence[UUID]
) -> list[Tag]:
    """Known keys only, at most 3 topics a chunk; a topic named twice keeps its best fit."""
    keys = {f"T{i}": t.id for i, t in enumerate(topics, start=1)}
    fits: dict[UUID, dict[UUID, float]] = {}
    for entry in output.chunks:
        if not 1 <= entry.chunk <= len(chunk_ids):
            continue
        kept = fits.setdefault(chunk_ids[entry.chunk - 1], {})
        for fit in entry.topics:
            topic_id = keys.get(fit.topic.strip().upper())
            if topic_id is None or (topic_id not in kept and len(kept) >= MAX_TOPICS_PER_CHUNK):
                continue
            kept[topic_id] = max(kept.get(topic_id, 0.0), SCORES[fit.fit])
    return [Tag(c, t, s) for c, kept in fits.items() for t, s in kept.items()]


def batches(chunks: Sequence[tuple[UUID, UUID]]) -> list[list[UUID]]:
    """Up to BATCH chunks of one material each, so a batch reads as one document."""
    return [
        list(batch)
        for _, run in groupby(chunks, key=lambda c: c[1])
        for batch in batched((chunk for chunk, _ in run), BATCH)
    ]


def outline_lines(rows: Sequence[tuple[str, str, list[str], str]]) -> list[str]:
    """Rows of (material title, kind, heading path, opening words) in reading order, as one line
    per new heading under a line per material."""
    lines: list[str] = []
    for (title, kind), run in groupby(rows, key=lambda r: (r[0], r[1])):
        lines.append(f"{title} ({kind})")
        last = None
        for _, _, path, opening in run:
            line = "- " + (" > ".join(path) if path else " ".join(opening.split()))
            if line != last:
                lines.append(line)
            last = line
    return lines[:OUTLINE_LINES]


def proposal_prompt(known: Sequence[str], lines: Sequence[str]) -> str:
    have = (
        f"The course already has these topics: {'; '.join(known)}."
        if known
        else "The course has no topics yet."
    )
    return f"{have}\n\n{untrusted('material_headings', chr(10).join(lines))}"


def new_proposals(output: TopicProposal, known: Sequence[str]) -> list[ProposedTopic]:
    """Suggestions the course does not have, each name once, ignoring case."""
    seen = {name.lower() for name in known}
    out: list[ProposedTopic] = []
    for t in output.topics:
        name = " ".join(t.name.split())
        if name and name.lower() not in seen:
            seen.add(name.lower())
            out.append(t.model_copy(update={"name": name}))
    return out[:MAX_SUGGESTIONS]


# Database work for the workflows


def _live(user_id: UUID, course_id: UUID) -> list[ColumnElement[bool]]:
    """Chunks of the course's materials that are in use: not archived, not failed."""
    return [
        Chunk.user_id == user_id,
        Chunk.course_id == course_id,
        Material.archived_at.is_(None),
        Material.status.in_([MaterialStatus.ingesting, MaterialStatus.indexed]),
    ]


async def _chunks(db: AsyncSession, *where: ColumnElement[bool]) -> list[tuple[UUID, UUID]]:
    query = (
        select(Chunk.id, Chunk.material_id)
        .join(Material, Material.id == Chunk.material_id)
        .where(*where)
        .order_by(Material.created_at, Material.id, Chunk.ordinal)
    )
    return [(c, m) for c, m in await db.execute(query)]


async def material_job(user_id: UUID, course_id: UUID, material_id: UUID) -> TagJob:
    """A material's chunks against all of the course's topics (ingestion)."""
    async with transaction() as db:
        topics = await courses.topic_briefs(db, user_id, course_id)
        chunks = await _chunks(db, Chunk.user_id == user_id, Chunk.material_id == material_id)
    return TagJob(user_id, course_id, topics, chunks)


async def new_topics_job(user_id: UUID, course_id: UUID, names: Sequence[str]) -> TagJob | None:
    """The course's chunks against topics just added (TopicsUpdated). None when there is
    nothing to tag: no names, topics deleted since, an archived course or no chunks."""
    wanted = {n.lower() for n in names}
    if not wanted:
        return None
    async with transaction() as db:
        try:
            await courses.get_course(db, user_id, course_id)
        except NotFound:
            return None
        briefs = await courses.topic_briefs(db, user_id, course_id)
        topics = [t for t in briefs if t.name.lower() in wanted]
        chunks = await _chunks(db, *_live(user_id, course_id)) if topics else []
    return TagJob(user_id, course_id, topics, chunks) if chunks else None


async def chunk_texts(user_id: UUID, ids: Sequence[UUID]) -> list[ChunkText]:
    """The chunks in `ids` order. Chunks never change, so a replay builds the same prompt; one
    removed since is blank, which keeps the numbering."""
    query = (
        select(
            Chunk.id, Material.title, Chunk.page_no, Chunk.slide_no, Chunk.heading_path, Chunk.text
        )
        .join(Material, Material.id == Chunk.material_id)
        .where(Chunk.user_id == user_id, Chunk.id.in_(ids))
    )
    async with transaction() as db:
        found = {
            chunk_id: ChunkText(title, page, slide, path, text)
            for chunk_id, title, page, slide, path, text in await db.execute(query)
        }
    return [found.get(i, ChunkText("", None, None, [], "")) for i in ids]


async def insert_tags(db: AsyncSession, user_id: UUID, tags: Sequence[Tag]) -> int:
    """Tags whose chunk and topic still exist, both locked against deletion until commit; a tag
    that exists stays. Returns the number of chunks tagged."""
    if not tags:
        return 0
    topics = await courses.lock_topics(db, user_id, {t.topic_id for t in tags})
    chunks = set(
        await db.scalars(
            select(Chunk.id)
            .where(Chunk.user_id == user_id, Chunk.id.in_({t.chunk_id for t in tags}))
            .with_for_update(read=True, key_share=True)
        )
    )
    rows = [
        {"chunk_id": t.chunk_id, "topic_id": t.topic_id, "user_id": user_id, "score": t.score}
        for t in tags
        if t.topic_id in topics and t.chunk_id in chunks
    ]
    if rows:
        await db.execute(insert(ChunkTopic).on_conflict_do_nothing(), rows)
    return len({r["chunk_id"] for r in rows})


async def save_new_topic_tags(job: TagJob, tags: Sequence[Tag]) -> int:
    """Insert the tags and emit ChunksTagged, so the topic map refreshes."""
    async with transaction() as db:
        tagged = await insert_tags(db, job.user_id, tags)
        event = ChunksTagged(
            course_id=job.course_id, topic_ids=[t.id for t in job.topics], chunk_count=tagged
        )
        await emit(db, new_event(event, aggregate_id=job.course_id, user_id=job.user_id))
    return tagged


async def material_topics(db: AsyncSession, material_id: UUID) -> list[UUID]:
    """The topics a material's chunks are tagged with."""
    query = (
        select(ChunkTopic.topic_id)
        .distinct()
        .join(Chunk, Chunk.id == ChunkTopic.chunk_id)
        .where(Chunk.material_id == material_id)
    )
    return sorted(await db.scalars(query))
