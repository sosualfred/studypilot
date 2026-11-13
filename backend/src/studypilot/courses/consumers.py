"""Courses consumers: outline extraction (AI.md 7.2, INTEGRATIONS.md 4)."""

import asyncio

import structlog
from dbos import DBOS
from pydantic_ai.messages import UserContent

from studypilot.ai.run import failure_detail, failure_reason, run_structured
from studypilot.capture.inputs import PageText, prompt_parts, render_pdf, untrusted
from studypilot.courses import outlines
from studypilot.courses.agents import outline_extractor
from studypilot.courses.ai_schemas import OutlineExtraction
from studypilot.courses.events import OutlineSubmitted
from studypilot.courses.outlines import OutlineJob
from studypilot.events import consumer, load_event
from studypilot.materials.ingest import isolated
from studypilot.materials.parsing import word_markdown
from studypilot.storage import base as storage

log = structlog.get_logger("studypilot.courses")


async def _read(key: str) -> bytes:
    return b"".join([c async for c in storage.get_storage().get_stream(key)])


@DBOS.step()
async def claim_outline(event_id: str) -> OutlineJob | None:
    event = await load_event(event_id)
    if event.user_id is None:  # outlines always belong to a user
        return None
    return await outlines.claim(event.payload_as(OutlineSubmitted).extraction_id, event.user_id)


def _word(job: OutlineJob) -> bool:
    return job.storage_key.endswith(".docx")


@DBOS.step(retries_allowed=True, max_attempts=3)
async def render_outline(job: OutlineJob) -> None:
    """Each page as a PNG with its text layer, stored so the prompt and the review UI read them.
    A Word outline becomes Docling's Markdown instead, in a process of its own."""
    store = storage.get_storage()
    data = await _read(job.storage_key)
    if _word(job):
        markdown = await asyncio.to_thread(isolated, word_markdown, data)
        key = outlines.page_key(job.user_id, job.outline_id, 1, "md")
        cut = markdown[: outlines.OUTLINE_MAX_CHARS]  # ponytail: the rest of a long one is left out
        return await store.put(key, cut.encode(), "text/markdown")
    for n, (png, text) in enumerate(render_pdf(data), start=1):
        await store.put(outlines.page_key(job.user_id, job.outline_id, n, "png"), png, "image/png")
        await store.put(
            outlines.page_key(job.user_id, job.outline_id, n, "json"),
            text.to_json(),
            "application/json",
        )


async def _prompt(job: OutlineJob) -> list[UserContent]:
    """Built from stored objects only, so a replay builds the same prompt. A Word outline is one
    page of text, its tables kept as Markdown."""
    if _word(job):
        text = await _read(outlines.page_key(job.user_id, job.outline_id, 1, "md"))
        return [job.context, "Page 1", untrusted("docx_text", text.decode(), page=1)]
    pages: list[tuple[bytes, PageText]] = []
    for n in range(1, job.page_count + 1):
        png = await _read(outlines.page_key(job.user_id, job.outline_id, n, "png"))
        text = await _read(outlines.page_key(job.user_id, job.outline_id, n, "json"))
        pages.append((png, PageText.from_json(text)))
    return prompt_parts(job.context, pages=pages)


@DBOS.step()  # DBOS records step outputs, not inputs, so passing the extraction costs nothing
async def save_outline(job: OutlineJob, extraction: OutlineExtraction) -> int:
    return await outlines.save(job, extraction)


@DBOS.step()
async def fail_outline(job: OutlineJob, reason: str) -> None:
    await outlines.fail(job, reason)


@consumer("OutlineSubmitted", name="courses.extract_outline", queue="llm")
@DBOS.workflow()
async def extract_outline(event_id: str) -> None:
    """Render, extract, check, then save the result for review, or mark the outline failed."""
    job = await claim_outline(event_id)
    if job is None:
        return
    try:
        await render_outline(job)
        prompt = await _prompt(job)
        output = await run_structured(outline_extractor, prompt, deps=None, user_id=job.user_id)
        found = await save_outline(job, output)
        log.info("outline_extracted", outline_id=str(job.outline_id), components=found)
    except Exception as e:  # DBOS cancellation is a BaseException and passes through
        log.warning(
            "outline_failed",
            outline_id=str(job.outline_id),
            error=type(e).__name__,
            detail=failure_detail(e),
        )
        await fail_outline(job, failure_reason(e))
