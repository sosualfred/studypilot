"""Materials consumers: ingestion (INTEGRATIONS.md 6, AI.md 7.3), one file at a time."""

import asyncio

import structlog
from dbos import DBOS

from studypilot.events import consumer, load_event
from studypilot.materials import ingest
from studypilot.materials.events import MaterialUploaded
from studypilot.materials.ingest import IngestJob
from studypilot.materials.parsing import ChunkDraft
from studypilot.storage import base as storage

log = structlog.get_logger("studypilot.materials")


@DBOS.step()
async def claim_material(event_id: str) -> IngestJob | None:
    event = await load_event(event_id)
    if event.user_id is None:  # materials always belong to a user
        return None
    return await ingest.claim(event.payload_as(MaterialUploaded).material_id, event.user_id)


@DBOS.step()  # no retries: a file that does not parse will not parse the second time either
async def parse_material(job: IngestJob) -> list[ChunkDraft]:
    data = b"".join([c async for c in storage.get_storage().get_stream(job.storage_key)])
    return await asyncio.to_thread(ingest.parse, data, job.ext)


@DBOS.step()  # DBOS records step outputs, not inputs, so passing the drafts costs nothing
async def index_material(job: IngestJob, drafts: list[ChunkDraft]) -> int:
    return await ingest.index(job, drafts)


@DBOS.step()
async def fail_material(job: IngestJob, reason: str) -> None:
    await ingest.fail(job, reason)


@consumer("MaterialUploaded", name="materials.ingest", queue="ingest")
@DBOS.workflow()
async def ingest_material(event_id: str) -> None:
    """Claim, parse, then index, or mark the material failed (retryable)."""
    job = await claim_material(event_id)
    if job is None:
        return
    try:
        drafts = await parse_material(job)
    except Exception as e:  # DBOS cancellation is a BaseException and passes through
        log.warning("material_failed", material_id=str(job.material_id), error=type(e).__name__)
        await fail_material(job, "parse_failed")
        return
    try:
        found = await index_material(job, drafts)
    except Exception as e:
        log.warning("material_failed", material_id=str(job.material_id), error=type(e).__name__)
        await fail_material(job, "error")
        return
    log.info("material_indexed", material_id=str(job.material_id), chunks=found)
