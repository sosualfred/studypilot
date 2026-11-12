"""Materials consumers: ingestion (INTEGRATIONS.md 6, AI.md 7.3), one file at a time."""

import asyncio

import structlog
from dbos import DBOS

from studypilot.ai.run import failure_detail, run_structured
from studypilot.capture.inputs import model_image
from studypilot.events import consumer, load_event
from studypilot.materials import ingest, service
from studypilot.materials.agents import page_transcriber
from studypilot.materials.events import MaterialUploaded
from studypilot.materials.ingest import IngestJob, Parsed
from studypilot.materials.parsing import ChunkDraft, page_png
from studypilot.storage import base as storage

log = structlog.get_logger("studypilot.materials")


@DBOS.step()
async def claim_material(event_id: str) -> IngestJob | None:
    event = await load_event(event_id)
    if event.user_id is None:  # materials always belong to a user
        return None
    return await ingest.claim(event.payload_as(MaterialUploaded).material_id, event.user_id)


async def _read(key: str) -> bytes:
    return b"".join([c async for c in storage.get_storage().get_stream(key)])


@DBOS.step()  # no retries: a file that does not parse will not parse the second time either
async def parse_material(job: IngestJob) -> Parsed:
    data = await _read(job.storage_key)
    return await asyncio.to_thread(ingest.isolated, ingest.parse, data, job.ext)


@DBOS.step(retries_allowed=True, max_attempts=3)
async def store_pages(job: IngestJob, pages: list[int]) -> None:
    """Render the pages page_transcriber reads; the file route serves them too."""
    data = await _read(job.storage_key)
    for n in pages:
        png = await asyncio.to_thread(page_png, data, n)
        key = service.page_key(job.user_id, job.material_id, n, "png")
        await storage.get_storage().put(key, png, "image/png")


async def _transcribe(job: IngestJob, page: int) -> str:
    """Built from the stored page only, so a replay builds the same prompt."""
    png = await _read(service.page_key(job.user_id, job.material_id, page, "png"))
    prompt = [f"Page {page} of a course file.", model_image(png, "image/png")]
    output = await run_structured(page_transcriber, prompt, deps=None, user_id=job.user_id)
    return output.markdown


@DBOS.step()  # DBOS records step outputs, not inputs, so passing the drafts costs nothing
async def index_material(job: IngestJob, drafts: list[ChunkDraft]) -> int:
    return await ingest.index(job, drafts)


@DBOS.step()
async def fail_material(job: IngestJob, reason: str) -> None:
    await ingest.fail(job, reason)


async def _transcribed(job: IngestJob, parsed: Parsed) -> list[ChunkDraft]:
    """The drafts with each page page_transcriber reads replaced by its transcript."""
    drafts = parsed.drafts
    if parsed.transcribe:
        await store_pages(job, parsed.transcribe)
    for page in parsed.transcribe:
        try:
            markdown = await _transcribe(job, page)
        except Exception as e:  # a budget stop or model trouble: keep Docling's text
            log.warning(
                "page_not_transcribed",
                material_id=str(job.material_id),
                page=page,
                error=type(e).__name__,
                detail=failure_detail(e),
            )
            continue
        drafts = ingest.with_transcript(drafts, page, markdown, slides=parsed.slides)
    return drafts


async def _fail(job: IngestJob, reason: str, e: Exception) -> None:
    log.warning(
        "material_failed", material_id=str(job.material_id), reason=reason, error=type(e).__name__
    )
    await fail_material(job, reason)


@consumer("MaterialUploaded", name="materials.ingest", queue="ingest")
@DBOS.workflow()
async def ingest_material(event_id: str) -> None:
    """Claim, parse, transcribe, then index. Any error marks the material failed, which the user
    can retry, so a material never stays ingesting."""
    job = await claim_material(event_id)
    if job is None:
        return
    try:
        parsed = await parse_material(job)
    except Exception as e:  # DBOS cancellation is a BaseException and passes through
        return await _fail(job, "parse_failed", e)
    try:  # anything else, a replay across a change to these steps included
        found = await index_material(job, await _transcribed(job, parsed))
    except Exception as e:
        return await _fail(job, "error", e)
    log.info("material_indexed", material_id=str(job.material_id), chunks=found)
