"""Materials consumers: ingestion, one file at a time, topic tagging and topic notes
(INTEGRATIONS.md 6, AI.md 7.3 and 7.4)."""

import asyncio
from uuid import UUID

import structlog
from dbos import DBOS

from studypilot.ai.run import failure_detail, failure_reason, run_agent, run_structured, web_pages
from studypilot.capture.inputs import model_image
from studypilot.courses.events import TopicsUpdated
from studypilot.events import consumer, load_event
from studypilot.materials import ingest, notes, service, tagging
from studypilot.materials.agents import note_writer, page_transcriber, topic_tagger
from studypilot.materials.ai_schemas import NoteDraft
from studypilot.materials.events import MaterialUploaded, NotesRequested
from studypilot.materials.ingest import IngestJob, Parsed
from studypilot.materials.notes import NotesJob
from studypilot.materials.parsing import ChunkDraft
from studypilot.materials.tagging import Tag, TagJob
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
        png = await asyncio.to_thread(service.page_png, data, n)
        key = service.page_key(job.user_id, job.material_id, n, "png")
        await storage.get_storage().put(key, png, "image/png")


async def _transcribe(job: IngestJob, page: int) -> str:
    """Built from stored objects only, so a replay builds the same prompt. An uploaded image is
    its own page."""
    if job.ext in ingest.IMAGE_EXTS:
        image = model_image(await _read(job.storage_key), ingest.IMAGE_EXTS[job.ext])
    else:
        png = await _read(service.page_key(job.user_id, job.material_id, page, "png"))
        image = model_image(png, "image/png")
    prompt = [f"Page {page} of a course file.", image]
    output = await run_structured(page_transcriber, prompt, deps=None, user_id=job.user_id)
    return output.markdown


@DBOS.step()  # DBOS records step outputs, not inputs, so passing the drafts costs nothing
async def store_chunks(job: IngestJob, drafts: list[ChunkDraft]) -> int:
    return await ingest.store(job, drafts)


@DBOS.step()
async def material_tag_job(job: IngestJob) -> TagJob:
    return await tagging.material_job(job.user_id, job.course_id, job.material_id)


@DBOS.step()
async def finish_material(job: IngestJob, chunk_count: int, tags: list[Tag]) -> list[UUID]:
    return await ingest.finish(job, chunk_count, tags)


@DBOS.step()
async def fail_material(job: IngestJob, reason: str) -> None:
    await ingest.fail(job, reason)


async def _transcribed(job: IngestJob, parsed: Parsed) -> list[ChunkDraft]:
    """The drafts with each page page_transcriber reads replaced by its transcript."""
    drafts = parsed.drafts
    if parsed.transcribe and job.ext not in ingest.IMAGE_EXTS:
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
    """Claim, parse, transcribe, store the chunks, tag them, then mark the material indexed. Any
    error marks it failed, which the user can retry, so a material never stays ingesting."""
    job = await claim_material(event_id)
    if job is None:
        return
    try:
        parsed = await parse_material(job)
    except Exception as e:  # DBOS cancellation is a BaseException and passes through
        return await _fail(job, "parse_failed", e)
    try:  # anything else, a replay across a change to these steps included
        found = await store_chunks(job, await _transcribed(job, parsed))
        topics = await finish_material(job, found, await _tag(await material_tag_job(job)))
    except Exception as e:
        return await _fail(job, "error", e)
    log.info("material_indexed", material_id=str(job.material_id), chunks=found, topics=len(topics))


async def _tag(job: TagJob) -> list[Tag]:
    """topic_tagger over the job's chunks in batches. A batch the model cannot tag (a budget
    stop, model trouble) stays untagged and shows in the topic map's untagged list."""
    tags: list[Tag] = []
    for ids in tagging.batches(job.chunks) if job.topics else []:
        prompt = tagging.tag_prompt(job.topics, await tagging.chunk_texts(job.user_id, ids))
        try:
            output = await run_structured(topic_tagger, prompt, deps=None, user_id=job.user_id)
        except Exception as e:
            log.warning(
                "chunks_not_tagged",
                course_id=str(job.course_id),
                chunks=len(ids),
                error=type(e).__name__,
                detail=failure_detail(e),
            )
            continue
        tags += tagging.tags_from(output, job.topics, ids)
    return tags


@DBOS.step()
async def new_topics_job(event_id: str) -> TagJob | None:
    event = await load_event(event_id)
    if event.user_id is None:
        return None
    payload = event.payload_as(TopicsUpdated)
    return await tagging.new_topics_job(event.user_id, payload.course_id, payload.added)


@DBOS.step()
async def save_new_topic_tags(job: TagJob, tags: list[Tag]) -> int:
    return await tagging.save_new_topic_tags(job, tags)


@consumer("TopicsUpdated", name="materials.retag_new_topics", queue="llm")
@DBOS.workflow()
async def retag_new_topics(event_id: str) -> None:
    """Tag the course's chunks with the topics just added. Earlier tags stay, so only the new
    topics are sent to the model."""
    job = await new_topics_job(event_id)
    if job is None:
        return
    tagged = await save_new_topic_tags(job, await _tag(job))
    log.info("topics_tagged", course_id=str(job.course_id), topics=len(job.topics), chunks=tagged)


@DBOS.step()
async def claim_notes(event_id: str) -> NotesJob | None:
    event = await load_event(event_id)
    if event.user_id is None:
        return None
    return await notes.claim(event.payload_as(NotesRequested).request_id, event.user_id)


@DBOS.step()  # DBOS records step outputs, not inputs, so passing the draft costs nothing
async def save_notes(job: NotesJob, draft: NoteDraft, pages: dict[str, str]) -> int:
    return await notes.save(job, draft, pages)


@DBOS.step()
async def fail_notes(job: NotesJob, reason: str) -> None:
    await notes.fail(job, reason)


@consumer("NotesRequested", name="materials.generate_notes", queue="llm")
@DBOS.workflow()
async def generate_notes(event_id: str) -> None:
    """note_writer on the passages retrieved for the request and what the student gave it, with
    web search, then the citation check against the passages and the pages the run read. A failed
    run marks the request failed, and the user can ask again."""
    job = await claim_notes(event_id)
    if job is None:
        return
    try:
        prompt = notes.note_prompt(job.topic, job.detail, job.style, job.passages, job.ask)
        run = await run_agent(note_writer, prompt, deps=None, user_id=job.user_id)
        draft, pages = run.output, web_pages(run.all_messages())
        kept = await save_notes(job, draft, pages)
    except Exception as e:  # DBOS cancellation is a BaseException and passes through
        log.warning(
            "notes_failed",
            note_id=str(job.note_id),
            error=type(e).__name__,
            detail=failure_detail(e),
        )
        return await fail_notes(job, failure_reason(e))
    log.info(
        "notes_written",
        note_id=str(job.note_id),
        drafted=len(draft.paragraphs),
        kept=kept,
        pages_read=len(pages),
    )
