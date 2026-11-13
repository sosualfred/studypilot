"""Ingestion (INTEGRATIONS.md 6): claim an upload, parse it, embed and insert its chunks, then
save their topic tags and mark it indexed with MaterialIndexed. The DBOS workflow is in
consumers.py."""

import asyncio
import multiprocessing
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, select

from studypilot.ai.embeddings import count_tokens, embed_passages
from studypilot.core.db import transaction
from studypilot.events import emit, new_event
from studypilot.materials.events import MaterialFailed, MaterialIndexed
from studypilot.materials.models import (
    Chunk,
    ChunkKind,
    Material,
    MaterialKind,
    MaterialStatus,
    ParseMethod,
)
from studypilot.materials.parsing import (
    ChunkDraft,
    chunk,
    code_pieces,
    convert,
    is_slides,
    pages_to_transcribe,
    parser_version,
    pieces,
    transcript_drafts,
)
from studypilot.materials.tagging import Tag, insert_tags, material_topics

CHUNK_KIND = {
    MaterialKind.assignment: ChunkKind.assignment,
    MaterialKind.past_exam: ChunkKind.past_exam,
    MaterialKind.worked_example: ChunkKind.worked_example,
    MaterialKind.outline: ChunkKind.outline,
}  # lectures, notes, readings and the rest are plain content
# ponytail: a cap per file keeps one scanned book from spending the month's ingest budget; the
# rest of such a file keeps Docling's text.
MAX_TRANSCRIBED_PAGES = 30
IMAGE_EXTS = {"jpg": "image/jpeg", "png": "image/png"}  # an upload's types once re-encoded


def isolated[T](fn: Callable[..., T], *args: object) -> T:
    """`fn(*args)` in a process of its own, for Docling and the embedder: their models and
    memory go back to the system when it exits, and a file that runs it out of memory gets that
    process killed (BrokenProcessPool here), not the worker."""
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
        return pool.submit(fn, *args).result()


@dataclass(frozen=True)
class IngestJob:
    material_id: UUID
    user_id: UUID
    course_id: UUID
    kind: MaterialKind
    storage_key: str

    @property
    def ext(self) -> str:
        return Path(self.storage_key).suffix.lstrip(".")


async def claim(material_id: UUID, user_id: UUID) -> IngestJob | None:
    """Mark an uploaded material as ingesting. None when it was handled, archived or is gone."""
    async with transaction() as db:
        row = await db.scalar(
            select(Material)
            .where(Material.id == material_id, Material.user_id == user_id)
            .with_for_update()
        )
        if row is None or row.status != MaterialStatus.uploaded or row.archived_at is not None:
            return None
        row.status = MaterialStatus.ingesting
        return IngestJob(row.id, user_id, row.course_id, row.kind, row.storage_key)


@dataclass(frozen=True)
class Parsed:
    drafts: list[ChunkDraft]
    transcribe: list[int]  # PDF pages for page_transcriber
    slides: bool


def parse(data: bytes, ext: str) -> Parsed:
    """CPU-bound: run it in a thread. Code files and images skip Docling: an image is one page
    for page_transcriber."""
    if ext in {"java", "py", "ts", "js", "c", "cpp"}:
        return Parsed(chunk(code_pieces(data.decode("utf-8")), count_tokens), [], slides=False)
    if ext in IMAGE_EXTS:
        return Parsed([], [1], slides=False)
    doc = convert(data, ext)
    slides = ext == "pdf" and is_slides(doc)
    pages = pages_to_transcribe(doc)[:MAX_TRANSCRIBED_PAGES] if ext == "pdf" else []
    # A page for page_transcriber gets chunks of its own, so its transcript can replace them.
    runs = groupby(pieces(doc), lambda p: p.page_no if p.page_no in pages else None)
    drafts = [
        d
        for _, run in runs
        for d in chunk(list(run), count_tokens, slides=slides, pptx=ext == "pptx")
    ]
    return Parsed(drafts, pages, slides)


def with_transcript(
    drafts: list[ChunkDraft], page: int, markdown: str, *, slides: bool
) -> list[ChunkDraft]:
    """The drafts with one page's Docling chunks replaced by its transcript, in page order."""
    old = [d for d in drafts if d.page_no == page]
    path = old[0].heading_path if old else []
    new = transcript_drafts(markdown, page, path, count_tokens, slides=slides)
    return sorted([*(d for d in drafts if d.page_no != page), *new], key=lambda d: d.page_no or 0)


async def store(job: IngestJob, drafts: list[ChunkDraft]) -> int:
    """Embed, then insert the chunks in place of any a failed attempt left. The material stays
    ingesting until `finish`: committing the chunks first means a topic added meanwhile is
    tagged either by this workflow or by retag_new_topics."""
    texts = [d.text for d in drafts]
    vectors = await asyncio.to_thread(isolated, embed_passages, texts) if drafts else []
    async with transaction() as db:
        row = await db.get_one(Material, job.material_id, with_for_update=True)
        if row.status == MaterialStatus.indexed:  # a replay; never touch indexed chunks
            return len(drafts)
        await db.execute(delete(Chunk).where(Chunk.material_id == job.material_id))
        kind = CHUNK_KIND.get(job.kind, ChunkKind.content)
        db.add_all(
            Chunk(
                user_id=job.user_id,
                course_id=job.course_id,
                material_id=job.material_id,
                ordinal=i,
                kind=kind,
                text=d.text,
                token_count=d.token_count,
                page_no=d.page_no,
                slide_no=d.slide_no,
                heading_path=d.heading_path,
                bbox=d.bbox,
                parse_method=ParseMethod.vision if d.vision else ParseMethod.docling,
                embedding=v,
            )
            for i, (d, v) in enumerate(zip(drafts, vectors, strict=True))
        )
    return len(drafts)


async def finish(job: IngestJob, chunk_count: int, tags: Sequence[Tag]) -> list[UUID]:
    """In one transaction: the chunks' tags, the material indexed, and MaterialIndexed with the
    topics its chunks cover. A replay finds it indexed and changes nothing."""
    async with transaction() as db:
        row = await db.get_one(Material, job.material_id, with_for_update=True)
        if row.status == MaterialStatus.indexed:
            return await material_topics(db, job.material_id)
        await insert_tags(db, job.user_id, tags)
        topic_ids = await material_topics(db, job.material_id)
        row.status, row.error_code, row.parser_version = (
            MaterialStatus.indexed,
            None,
            parser_version(),
        )
        event = MaterialIndexed(
            material_id=job.material_id,
            course_id=job.course_id,
            chunk_count=chunk_count,
            topic_ids=topic_ids,
        )
        await emit(db, new_event(event, aggregate_id=job.material_id, user_id=job.user_id))
    return topic_ids


async def fail(job: IngestJob, reason: str) -> None:
    async with transaction() as db:
        row = await db.get_one(Material, job.material_id, with_for_update=True)
        row.status, row.error_code = MaterialStatus.failed, reason
        event = MaterialFailed(
            material_id=job.material_id, course_id=job.course_id, reason_code=reason
        )
        await emit(db, new_event(event, aggregate_id=job.material_id, user_id=job.user_id))
