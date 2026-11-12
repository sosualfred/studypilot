"""Capture consumers: deadline extraction (AI.md 7.1, INTEGRATIONS.md 3)."""

from dataclasses import dataclass
from uuid import UUID

import structlog
from dbos import DBOS
from pydantic_ai.exceptions import AgentRunError, ModelAPIError, UserError
from pydantic_ai.messages import UserContent
from sqlalchemy import select

from studypilot.ai.run import run_structured
from studypilot.auth import service as auth_service
from studypilot.capture import service
from studypilot.capture.agents import deadline_extractor
from studypilot.capture.ai_schemas import DeadlineExtraction
from studypilot.capture.events import CaptureReceived
from studypilot.capture.inputs import (
    PageText,
    extraction_context,
    model_image,
    prompt_parts,
    render_pdf,
)
from studypilot.capture.models import Capture, CaptureKind, CaptureStatus
from studypilot.core.db import transaction
from studypilot.core.errors import BudgetExhausted
from studypilot.core.time import utc_now
from studypilot.courses import service as courses
from studypilot.events import consumer, load_event
from studypilot.storage import base as storage

log = structlog.get_logger("studypilot.capture")


@dataclass(frozen=True)
class Job:
    capture_id: UUID
    user_id: UUID
    kind: CaptureKind
    storage_key: str | None
    mime: str | None
    text: str | None
    context: str  # today, timezone, courses and terms, for the prompt


async def _read(key: str) -> bytes:
    return b"".join([c async for c in storage.get_storage().get_stream(key)])


def _file_key(job: Job) -> str:
    if job.storage_key is None:
        raise ValueError(f"{job.kind} capture {job.capture_id} has no stored file")
    return job.storage_key


@DBOS.step()
async def start_extraction(capture_id: UUID, user_id: UUID) -> Job | None:
    """Claim a received capture (status extracting) and gather the prompt context."""
    async with transaction() as db:
        capture = await db.scalar(
            select(Capture)
            .where(Capture.id == capture_id, Capture.user_id == user_id)
            .with_for_update()
        )
        if capture is None or capture.status != CaptureStatus.received:
            return None  # already handled, or gone
        capture.status = CaptureStatus.extracting
        tz = await auth_service.user_timezone(db, user_id)
        briefs = await courses.course_briefs(db, user_id)
        terms = await courses.known_terms(db, user_id)
    context = extraction_context(
        utc_now(),
        tz,
        [(c.code, c.title) for c in briefs],
        [(t.key, t.starts_on, t.ends_on) for t in terms],
    )
    return Job(
        capture_id,
        user_id,
        capture.kind,
        capture.storage_key,
        capture.mime,
        capture.text_content,
        context,
    )


@DBOS.step(retries_allowed=True, max_attempts=3)
async def render_pages(job: Job) -> int:
    """Render each PDF page to PNG and save its text layer next to it; returns the page count."""
    pages = render_pdf(await _read(_file_key(job)))
    store = storage.get_storage()
    for n, (png, text) in enumerate(pages, start=1):
        await store.put(service.page_key(job.user_id, job.capture_id, n, "png"), png, "image/png")
        await store.put(
            service.page_key(job.user_id, job.capture_id, n, "json"),
            text.to_json(),
            "application/json",
        )
    return len(pages)


async def _prompt(job: Job, page_count: int) -> tuple[list[UserContent], dict[int, PageText]]:
    """The prompt and the PDF text layers. Reads stored objects only, so a replay builds the
    same prompt."""
    if job.kind == CaptureKind.text:
        return prompt_parts(job.context, text=job.text or ""), {}
    if job.kind == CaptureKind.image:
        image = model_image(await _read(_file_key(job)), job.mime or "image/jpeg")
        return prompt_parts(job.context, image=image), {}
    pngs: list[bytes] = []
    pages: dict[int, PageText] = {}
    for n in range(1, page_count + 1):
        pngs.append(await _read(service.page_key(job.user_id, job.capture_id, n, "png")))
        pages[n] = PageText.from_json(
            await _read(service.page_key(job.user_id, job.capture_id, n, "json"))
        )
    return prompt_parts(job.context, pages=list(zip(pngs, pages.values(), strict=True))), pages


@DBOS.step()  # DBOS records step outputs, not inputs, so passing the extraction costs nothing
async def save_candidates(
    job: Job, extraction: DeadlineExtraction, pages: dict[int, PageText]
) -> int:
    return len(await service.save_extraction(job.user_id, job.capture_id, extraction, pages))


@DBOS.step()
async def fail_capture(job: Job, reason_code: str) -> None:
    await service.fail_extraction(job.user_id, job.capture_id, reason_code)


def _reason(error: Exception) -> str:
    if isinstance(error, BudgetExhausted):
        return "budget_exhausted"
    if isinstance(error, ModelAPIError):
        return "model_unavailable"
    if isinstance(error, AgentRunError):
        return "invalid_output"
    return "error"


@consumer("CaptureReceived", name="capture.extract_deadlines", queue="llm")
@DBOS.workflow()
async def extract_deadlines(event_id: str) -> None:
    """Load, prepare, extract, then save candidates or mark the capture failed (retryable)."""
    event = await load_event(event_id)
    received = event.payload_as(CaptureReceived)
    if event.user_id is None:  # captures always belong to a user
        return
    job = await start_extraction(received.capture_id, event.user_id)
    if job is None:
        return
    try:
        page_count = await render_pages(job) if job.kind == CaptureKind.pdf else 0
        prompt, pages = await _prompt(job, page_count)
        output = await run_structured(deadline_extractor, prompt, deps=None, user_id=job.user_id)
        found = await save_candidates(job, output, pages)
        log.info("capture_extracted", capture_id=str(job.capture_id), candidates=found)
    except Exception as e:  # DBOS cancellation is a BaseException and passes through
        log.warning(
            "capture_failed",
            capture_id=str(job.capture_id),
            error=type(e).__name__,
            # The provider's status and error body, or a setup hint; never the prompt or output.
            detail=str(e)[:500] if isinstance(e, ModelAPIError | UserError) else None,
        )
        await fail_capture(job, _reason(e))
