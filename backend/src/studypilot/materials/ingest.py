"""Ingestion (INTEGRATIONS.md 6): claim an upload, parse it, then embed and insert its chunks
in one transaction with MaterialIndexed. The DBOS workflow is in consumers.py."""

import asyncio
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import select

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
    parser_version,
    pieces,
)

CHUNK_KIND = {
    MaterialKind.assignment: ChunkKind.assignment,
    MaterialKind.past_exam: ChunkKind.past_exam,
    MaterialKind.worked_example: ChunkKind.worked_example,
    MaterialKind.outline: ChunkKind.outline,
}  # lectures, notes, readings and the rest are plain content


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


def parse(data: bytes, ext: str) -> list[ChunkDraft]:
    """CPU-bound: run it in a thread. Code files skip Docling."""
    if ext in {"java", "py", "ts", "js", "c", "cpp"}:
        return chunk(code_pieces(data.decode("utf-8")), count_tokens)
    doc = convert(data, ext)
    slides = ext == "pdf" and is_slides(doc)
    return chunk(pieces(doc), count_tokens, slides=slides, pptx=ext == "pptx")


async def index(job: IngestJob, drafts: list[ChunkDraft]) -> int:
    """Embed, then in one transaction insert the chunks, mark the material indexed and emit
    MaterialIndexed. A replay finds it indexed and changes nothing."""
    vectors = await asyncio.to_thread(embed_passages, [d.text for d in drafts]) if drafts else []
    async with transaction() as db:
        row = await db.get_one(Material, job.material_id, with_for_update=True)
        if row.status == MaterialStatus.indexed:
            return len(drafts)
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
                parse_method=ParseMethod.docling,
                embedding=v,
            )
            for i, (d, v) in enumerate(zip(drafts, vectors, strict=True))
        )
        row.status, row.error_code, row.parser_version = (
            MaterialStatus.indexed,
            None,
            parser_version(),
        )
        event = MaterialIndexed(
            material_id=job.material_id, course_id=job.course_id, chunk_count=len(drafts)
        )
        await emit(db, new_event(event, aggregate_id=job.material_id, user_id=job.user_id))
    return len(drafts)


async def fail(job: IngestJob, reason: str) -> None:
    async with transaction() as db:
        row = await db.get_one(Material, job.material_id, with_for_update=True)
        row.status, row.error_code = MaterialStatus.failed, reason
        event = MaterialFailed(
            material_id=job.material_id, course_id=job.course_id, reason_code=reason
        )
        await emit(db, new_event(event, aggregate_id=job.material_id, user_id=job.user_id))
