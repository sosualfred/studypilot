"""Materials (API.md 4, INTEGRATIONS.md 6): upload, list, edit, archive and retry, plus topic
suggestions and coverage (M-06) and hybrid retrieval (M-07). Ingestion and tagging run in
consumers.py."""

import asyncio
from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
import structlog
from sqlalchemy import ColumnElement, Text, exists, func, select, text
from sqlalchemy.dialects.postgresql import TSQUERY
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.ai.embeddings import embed_query
from studypilot.ai.guardrails import no_cite_marks
from studypilot.ai.run import failure_detail, run_structured
from studypilot.capture.uploads import reencode_image
from studypilot.core.errors import (
    BudgetExhausted,
    Conflict,
    FieldError,
    NotFound,
    UpstreamUnavailable,
    ValidationFailed,
)
from studypilot.core.ids import new_id
from studypilot.core.time import utc_now
from studypilot.courses import service as courses
from studypilot.courses.service import TopicBrief
from studypilot.events import emit, new_event
from studypilot.materials import tagging
from studypilot.materials.agents import topic_proposer
from studypilot.materials.ai_schemas import CheckedParagraph, ProposedTopic
from studypilot.materials.events import AssignmentSubmitted, MaterialUploaded
from studypilot.materials.models import (
    AssignmentStatus,
    Chunk,
    ChunkKind,
    ChunkTopic,
    Material,
    MaterialKind,
    MaterialStatus,
    Note,
    NoteDetail,
    NoteStatus,
    TopicNotes,
)
from studypilot.materials.schemas import (
    Citation,
    MaterialPatch,
    SearchHit,
    TopicChunkCount,
    TopicCoverageOut,
    UntaggedChunk,
)
from studypilot.materials.uploads import check_material
from studypilot.storage import base as storage

log = structlog.get_logger("studypilot.materials")


def page_key(user_id: UUID, material_id: UUID, page: int, ext: str) -> str:
    """Where ingestion stores a rendered page (M-05)."""
    return storage.check_key(f"u/{user_id}/material/{material_id}/pages/{page}.{ext}")


def page_png(data: bytes, page_no: int) -> bytes:
    """One PDF page as a PNG at 150 DPI, capped at 2048 pixels."""
    document: Any = cast(Any, pdfium).PdfDocument(data)  # partial type hints upstream
    try:
        page = document[page_no - 1]
        width, height = page.get_size()
        out = BytesIO()
        page.render(scale=min(150 / 72, 2048 / max(width, height))).to_pil().save(out, "PNG")
        return out.getvalue()
    finally:
        document.close()


async def page_image(row: Material, page: int) -> str:
    """The storage key of a page's PNG. Ingestion stores the pages page_transcriber reads; any
    other PDF page is rendered and stored the first time a citation opens it (M-08)."""
    key = page_key(row.user_id, row.id, page, "png")
    store = storage.get_storage()
    if row.mime == "application/pdf" and not await store.exists(key):
        data = b"".join([c async for c in store.get_stream(row.storage_key)])
        await store.put(key, await asyncio.to_thread(page_png, data, page), "image/png")
    return key


def _status(kind: MaterialKind, status: AssignmentStatus | None) -> AssignmentStatus | None:
    """An assignment always has a status, active by default; other kinds have none."""
    if kind == MaterialKind.assignment:
        return status or AssignmentStatus.active
    if status is not None:
        message = "only assignments have a status"
        raise ValidationFailed(errors=[FieldError(field="assignment_status", message=message)])
    return None


async def upload_material(
    db: AsyncSession,
    user_id: UUID,
    course_id: UUID,
    kind: MaterialKind,
    assignment_status: AssignmentStatus | None,
    title: str | None,
    data: bytes,
    filename: str | None,
) -> Material:
    """Check, store, insert and emit MaterialUploaded."""
    status = _status(kind, assignment_status)
    mime, ext, pages = await asyncio.to_thread(check_material, data, filename)
    if mime.startswith("image/"):  # no EXIF or GPS data is kept (AUTH_SECURITY.md 12)
        data, mime, ext = await asyncio.to_thread(reencode_image, data, mime)
    async with db.begin():
        await courses.get_course(db, user_id, course_id)  # 404 before anything is stored
    material_id = new_id()
    key = storage.object_key(user_id, "material", material_id, ext)
    # ponytail: as for captures, a failed insert after this leaves an orphan object.
    await storage.get_storage().put(key, data, mime)
    async with db.begin():
        row = Material(
            id=material_id,
            user_id=user_id,
            course_id=course_id,
            kind=kind,
            assignment_status=status,
            title=title or Path(filename or "").stem[:200] or "Untitled",
            storage_key=key,
            mime=mime,
            size_bytes=len(data),
            page_count=pages,
            status=MaterialStatus.uploaded,
        )
        db.add(row)
        await db.flush()
        event = MaterialUploaded(material_id=row.id, course_id=course_id, kind=kind, mime=mime)
        await emit(db, new_event(event, aggregate_id=row.id, user_id=user_id))
    return row


async def list_materials(db: AsyncSession, user_id: UUID, course_id: UUID) -> list[Material]:
    """A course's materials, newest first; archived ones are left out."""
    await courses.get_course(db, user_id, course_id)
    return list(
        await db.scalars(
            select(Material)
            .where(
                Material.user_id == user_id,
                Material.course_id == course_id,
                Material.archived_at.is_(None),
            )
            .order_by(Material.created_at.desc(), Material.id.desc())
        )
    )


async def get_material(db: AsyncSession, user_id: UUID, material_id: UUID) -> Material:
    row = await db.scalar(
        select(Material).where(
            Material.id == material_id,
            Material.user_id == user_id,
            Material.archived_at.is_(None),
        )
    )
    if row is None:
        raise NotFound("Material not found.")
    return row


async def update_material(
    db: AsyncSession, user_id: UUID, material_id: UUID, patch: MaterialPatch
) -> Material:
    """Kind, assignment status and title. Marking an assignment submitted emits
    AssignmentSubmitted."""
    async with db.begin():
        row = await get_material(db, user_id, material_id)
        kind = patch.kind or row.kind
        keep = row.assignment_status if kind == MaterialKind.assignment else None
        status = _status(kind, patch.assignment_status or keep)
        submitted = (
            status == AssignmentStatus.submitted
            and row.assignment_status != AssignmentStatus.submitted
        )
        row.kind, row.assignment_status = kind, status
        if patch.title is not None:
            row.title = patch.title
        if submitted:
            event = AssignmentSubmitted(material_id=row.id, course_id=row.course_id)
            await emit(db, new_event(event, aggregate_id=row.id, user_id=user_id))
    return row


async def archive_material(db: AsyncSession, user_id: UUID, material_id: UUID) -> None:
    """Hidden from lists and retrieval; the file and any chunks stay, so citations resolve."""
    async with db.begin():
        row = await get_material(db, user_id, material_id)
        row.archived_at = utc_now()


async def retry_material(db: AsyncSession, user_id: UUID, material_id: UUID) -> Material:
    """Queue a failed material for ingestion again."""
    async with db.begin():
        row = await get_material(db, user_id, material_id)
        if row.status != MaterialStatus.failed:
            raise Conflict("Only a failed material can be retried.")
        row.status, row.error_code = MaterialStatus.uploaded, None
        event = MaterialUploaded(
            material_id=row.id, course_id=row.course_id, kind=row.kind, mime=row.mime
        )
        await emit(db, new_event(event, aggregate_id=row.id, user_id=user_id))
    return row


@dataclass(frozen=True)
class MaterialText:
    """An indexed material's text, for capture to read deadlines from (M-21)."""

    course_id: UUID
    title: str
    kind: str
    chunks: list[tuple[list[str], str]]  # (heading path, text), in reading order


async def material_text(db: AsyncSession, user_id: UUID, material_id: UUID) -> MaterialText | None:
    """None when the material is archived or gone."""
    try:
        row = await get_material(db, user_id, material_id)
    except NotFound:
        return None
    rows = await db.execute(
        select(Chunk.heading_path, Chunk.text)
        .where(Chunk.user_id == user_id, Chunk.material_id == material_id)
        .order_by(Chunk.ordinal)
    )
    chunks = [(list(headings), text) for headings, text in rows]
    return MaterialText(row.course_id, row.title, str(row.kind), chunks)


# Topic suggestions and coverage (M-06, PRD CRS-6 and MAT-4)
UNTAGGED_LISTED = 100


def _indexed(user_id: UUID, course_id: UUID) -> list[ColumnElement[bool]]:
    """Chunks of the course's indexed, unarchived materials."""
    return [
        Chunk.user_id == user_id,
        Chunk.course_id == course_id,
        Material.archived_at.is_(None),
        Material.status == MaterialStatus.indexed,
    ]


async def suggest_topics(db: AsyncSession, user_id: UUID, course_id: UUID) -> list[ProposedTopic]:
    """topic_proposer on the headings of the course's materials. Runs while the user waits; the
    suggestions are not saved, and names the course has are left out."""
    async with db.begin():
        await courses.get_course(db, user_id, course_id)
        known = [t.name for t in await courses.topic_briefs(db, user_id, course_id)]
        query = (
            select(Material.title, Material.kind, Chunk.heading_path, func.left(Chunk.text, 120))
            .join(Material, Material.id == Chunk.material_id)
            .where(*_indexed(user_id, course_id))
            .order_by(Material.created_at, Material.id, Chunk.ordinal)
        )
        rows = [
            (title, kind, path, opening) for title, kind, path, opening in await db.execute(query)
        ]
    if not rows:
        raise Conflict("Topics are suggested from your materials. Upload one and let it be read.")
    prompt = tagging.proposal_prompt(known, tagging.outline_lines(rows))
    try:
        output = await run_structured(topic_proposer, prompt, deps=None, user_id=user_id)
    except BudgetExhausted:
        raise
    except Exception as e:
        log.warning(
            "topics_not_suggested",
            course_id=str(course_id),
            error=type(e).__name__,
            detail=failure_detail(e),
        )
        raise UpstreamUnavailable("Topic suggestions are not available now. Try again soon.") from e
    return tagging.new_proposals(output, known)


async def topic_coverage(db: AsyncSession, user_id: UUID, course_id: UUID) -> TopicCoverageOut:
    """Chunks tagged, chunks per topic, and the first untagged chunks in reading order."""
    await courses.get_course(db, user_id, course_id)
    indexed = _indexed(user_id, course_id)
    total, tagged = (
        await db.execute(
            select(func.count(Chunk.id.distinct()), func.count(ChunkTopic.chunk_id.distinct()))
            .join(Material, Material.id == Chunk.material_id)
            .outerjoin(ChunkTopic, ChunkTopic.chunk_id == Chunk.id)
            .where(*indexed)
        )
    ).one()
    per_topic = await db.execute(
        select(ChunkTopic.topic_id, func.count())
        .join(Chunk, Chunk.id == ChunkTopic.chunk_id)
        .join(Material, Material.id == Chunk.material_id)
        .where(*indexed)
        .group_by(ChunkTopic.topic_id)
    )
    untagged = await db.execute(
        select(
            Chunk.id,
            Chunk.material_id,
            Material.title,
            Chunk.page_no,
            Chunk.slide_no,
            Chunk.heading_path,
            func.left(Chunk.text, 200),
        )
        .join(Material, Material.id == Chunk.material_id)
        .where(*indexed, ~exists().where(ChunkTopic.chunk_id == Chunk.id))
        .order_by(Material.created_at, Material.id, Chunk.ordinal)
        .limit(UNTAGGED_LISTED)
    )
    return TopicCoverageOut(
        chunk_count=total,
        tagged_count=tagged,
        topics=[TopicChunkCount(topic_id=t, chunk_count=n) for t, n in per_topic],
        untagged=[
            UntaggedChunk(
                id=c,
                material_id=m,
                material_title=title,
                page_no=page,
                slide_no=slide,
                heading_path=path,
                preview=preview,
            )
            for c, m, title, page, slide, path, preview in untagged
        ],
    )


# Hybrid retrieval (ALGORITHMS.md 18, AI.md 8)
RRF_K = 60
DEPTH = 20  # candidates from each list
PER_PAGE = 2  # chunks of one material page in the results


def fuse(*ranked: list[UUID]) -> list[tuple[UUID, float]]:
    """Reciprocal rank fusion: each list adds 1 / (60 + rank) for a chunk, ranks from 1. Highest
    first; a tie keeps the order the chunks first appeared in."""
    scores: dict[UUID, float] = {}
    for ids in ranked:
        for rank, chunk_id in enumerate(ids, 1):
            scores[chunk_id] = scores.get(chunk_id, 0.0) + 1 / (RRF_K + rank)
    return sorted(scores.items(), key=lambda item: -item[1])


def per_page(hits: list[SearchHit], limit: int) -> list[SearchHit]:
    """The first `limit` hits, with at most 2 from one material page or slide. Chunks without
    either (Markdown, Word, a web page) are each a place of their own."""
    seen: Counter[tuple[UUID, int]] = Counter()
    kept: list[SearchHit] = []
    for hit in hits:
        page = hit.page_no if hit.page_no is not None else hit.slide_no
        if page is not None:
            seen[hit.material_id, page] += 1
            if seen[hit.material_id, page] > PER_PAGE:
                continue
        kept.append(hit)
        if len(kept) == limit:
            break
    return kept


def topic_query(topic: TopicBrief) -> str:
    """What retrieval looks for on a topic: its name, description and objectives."""
    return "\n".join([topic.name, *filter(None, [topic.description]), *topic.objectives])


async def retrieve(
    db: AsyncSession,
    user_id: UUID,
    course_id: UUID,
    query: str,
    *,
    kinds: Collection[ChunkKind] = (),
    topic_ids: Collection[UUID] = (),
    exclude_active_assignments: bool = False,
    limit: int = 8,
) -> list[SearchHit]:
    """The course's chunks for `query`, best first: the 20 nearest the query's embedding and the
    20 best full-text matches on any of its words, fused by reciprocal rank, with at most 2 from
    one page. Only indexed, unarchived materials. `kinds` and `topic_ids` narrow the chunks (any
    of the topics); generation sets `exclude_active_assignments`. 404 for a course that is not
    the user's."""
    await courses.get_course(db, user_id, course_id)
    vector = await asyncio.to_thread(embed_query, query)
    where = _indexed(user_id, course_id)
    if kinds:
        where.append(Chunk.kind.in_(kinds))
    if topic_ids:
        tagged = (ChunkTopic.chunk_id == Chunk.id, ChunkTopic.topic_id.in_(topic_ids))
        where.append(exists().where(*tagged))
    if exclude_active_assignments:
        where.append(Material.assignment_status.is_distinct_from(AssignmentStatus.active))
    candidates = (
        select(Chunk.id).join(Material, Material.id == Chunk.material_id).where(*where).limit(DEPTH)
    )
    # The HNSW index filters after its search; an iterative scan goes on until 20 rows pass.
    await db.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    nearest = await db.scalars(candidates.order_by(Chunk.embedding.cosine_distance(vector)))
    # Any of the words: a question rarely has all of them in one chunk, so websearch_to_tsquery
    # (every word) found almost nothing; this took recall@8 from 0.86 to 0.90 (M-07 eval).
    words = func.plainto_tsquery("english", query).cast(Text)
    tsquery = func.replace(words, "&", "|").cast(TSQUERY)
    matches = await db.scalars(
        candidates.where(Chunk.tsv.bool_op("@@")(tsquery)).order_by(
            func.ts_rank_cd(Chunk.tsv, tsquery).desc(), Chunk.id
        )
    )
    fused = fuse(list(nearest), list(matches))
    rows = await db.execute(
        select(
            Chunk.id.label("chunk_id"),
            Chunk.material_id,
            Material.title.label("material_title"),
            Chunk.kind,
            Chunk.page_no,
            Chunk.slide_no,
            Chunk.heading_path,
            Chunk.text,
        )
        .join(Material, Material.id == Chunk.material_id)
        .where(Chunk.id.in_([chunk_id for chunk_id, _ in fused]))
    )
    found = {row["chunk_id"]: row for row in rows.mappings()}
    hits = [SearchHit.model_validate({**found[i], "score": score}) for i, score in fused]
    return per_page(hits, limit)


async def topic_passages(
    db: AsyncSession, user_id: UUID, topic_id: UUID, limit: int, *, also: str | None = None
) -> tuple[UUID, TopicBrief, list[SearchHit]]:
    """A topic's passages to generate from (notes, flashcards): chunks tagged with the topic,
    active assignments left out, best first; with the topic and its course. `also` adds to the
    query, such as what the student asked a draft for. 404 for a topic that is not the user's."""
    course_id, topic = await courses.topic_brief(db, user_id, topic_id)
    hits = await retrieve(
        db,
        user_id,
        course_id,
        "\n".join(filter(None, [topic_query(topic), also])),
        topic_ids=[topic_id],
        exclude_active_assignments=True,
        limit=limit,
    )
    return course_id, topic, hits


async def numbered_passages(user_id: UUID, chunk_ids: Sequence[UUID]) -> str:
    """The chunks as numbered data for a prompt, [C1] first; nothing for none. Chunks never
    change, so a replay builds the same prompt; one removed since is blank, which keeps the
    numbering."""
    if not chunk_ids:
        return ""
    return tagging.passage_block(await tagging.chunk_texts(user_id, chunk_ids))


NOTE_CHARS = 20_000  # as for a draft's `section`
JOIN = {"doc": "\n\n", "paragraph": "", "heading": "", "codeBlock": "", "tableRow": " | "}


def doc_text(node: Mapping[str, Any]) -> str:
    """A notes doc (Tiptap's JSON) as plain text: blocks a blank line apart, list items and table
    rows a line each, cells ` | ` apart, formulas as LaTeX. Citation chips and marks go."""
    kind = node.get("type")
    if kind == "text":
        return str(node.get("text", ""))
    if kind == "hardBreak":
        return "\n"
    if kind in ("inlineMath", "blockMath"):
        fence = "$$" if kind == "blockMath" else "$"
        return f"{fence}{cast(dict[str, Any], node.get('attrs') or {}).get('latex', '')}{fence}"
    content = node.get("content")
    children = cast(list[object], content) if isinstance(content, list) else []
    parts = [doc_text(cast(dict[str, Any], c)) for c in children if isinstance(c, dict)]
    kept = parts if kind == "tableRow" else [p for p in parts if p]  # a row keeps empty cells
    text = JOIN.get(str(kind), "\n").join(kept)
    return f"- {text}" if kind == "listItem" and text else text


async def note_seed(db: AsyncSession, user_id: UUID, topic_id: UUID) -> list[CheckedParagraph]:
    """The topic's newest ready topic note, the long one if any: what a new doc starts from.
    Drafts made from a doc are left out; the student may not have kept them."""
    rows = await db.scalars(
        select(Note)
        .where(Note.user_id == user_id, Note.topic_id == topic_id, Note.status == NoteStatus.ready)
        .order_by(Note.created_at.desc(), Note.id.desc())
    )
    mine = [r for r in rows if r.ask is None]
    best = next((r for r in mine if r.detail == NoteDetail.long), next(iter(mine), None))
    found = best.body.paragraphs if best and best.body else []
    # Notes from before M-25 can repeat passage numbers in the text.
    return [p.model_copy(update={"text_md": no_cite_marks(p.text_md)}) for p in found]


async def topic_note_text(db: AsyncSession, user_id: UUID, topic_id: UUID) -> str:
    """The student's notes on the topic as the notes page shows them, as text within 20,000
    characters, so questions use them too (M-27): the doc, or its seed before its first save."""
    doc = await db.scalar(
        select(TopicNotes.doc).where(TopicNotes.user_id == user_id, TopicNotes.topic_id == topic_id)
    )
    if doc is not None:
        text = doc_text(doc)
    else:
        text = "\n\n".join(p.text_md for p in await note_seed(db, user_id, topic_id))
    return text.strip()[:NOTE_CHARS]


EXAMPLE_KINDS = (ChunkKind.worked_example, ChunkKind.past_exam)


async def example_chunks(db: AsyncSession, user_id: UUID, chunk_ids: Collection[UUID]) -> set[UUID]:
    """Those of `chunk_ids` from worked examples and past exams, which generated questions must
    not copy (M-10)."""
    found = await db.scalars(
        select(Chunk.id).where(
            Chunk.user_id == user_id, Chunk.id.in_(chunk_ids), Chunk.kind.in_(EXAMPLE_KINDS)
        )
    )
    return set(found)


async def nearest_example(
    db: AsyncSession, user_id: UUID, course_id: UUID, vector: list[float]
) -> tuple[str, float] | None:
    """The course's worked-example or past-exam chunk most like `vector`, with its cosine
    similarity: the novelty gate's check against examples (ALGORITHMS.md 9). Every example of
    the course counts, tagged with the question's topics or not, archived or not, since the
    student has seen them either way. Exact: the HNSW index would filter after its search."""
    similarity = (1 - Chunk.embedding.cosine_distance(vector)).label("similarity")
    found = (
        await db.execute(
            select(Chunk.text, similarity)
            .where(
                Chunk.user_id == user_id,
                Chunk.course_id == course_id,
                Chunk.kind.in_(EXAMPLE_KINDS),
            )
            .order_by(similarity.desc())
            .limit(1)
        )
    ).first()
    return (found[0], float(found[1])) if found else None


async def citations(db: AsyncSession, user_id: UUID, chunk_ids: Collection[UUID]) -> list[Citation]:
    """What the citation viewer shows for each chunk, in reading order."""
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
        .where(Chunk.user_id == user_id, Chunk.id.in_(chunk_ids))
        .order_by(Material.created_at, Chunk.ordinal)
    )
    return [Citation.model_validate(dict(r)) for r in found.mappings()]
