"""Capture consumers: deadline extraction (AI.md 7.1, INTEGRATIONS.md 3)."""

from dataclasses import dataclass
from uuid import UUID

import structlog
from dbos import DBOS
from pydantic_ai.messages import UserContent
from sqlalchemy import select

from studypilot.ai.run import failure_detail, failure_reason, run_structured
from studypilot.auth import service as auth_service
from studypilot.capture import academic_events, service
from studypilot.capture.agents import deadline_extractor
from studypilot.capture.ai_schemas import DeadlineExtraction
from studypilot.capture.events import CaptureReceived
from studypilot.capture.inputs import (
    PageText,
    dated_passages,
    extraction_context,
    model_image,
    prompt_parts,
    render_pdf,
)
from studypilot.capture.models import Capture, CaptureKind, CaptureStatus
from studypilot.core.db import transaction
from studypilot.core.time import utc_now
from studypilot.courses import service as courses
from studypilot.courses.events import OutlineConfirmed
from studypilot.events import consumer, load_event
from studypilot.materials import service as materials
from studypilot.materials.events import MaterialIndexed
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
            detail=failure_detail(e),
        )
        await fail_capture(job, failure_reason(e))


@DBOS.step()
async def create_outline_events(event_id: str) -> int:
    envelope = await load_event(event_id)
    async with transaction() as db:
        return await academic_events.create_from_outline(
            db, envelope, envelope.payload_as(OutlineConfirmed)
        )


@consumer("OutlineConfirmed", name="capture.create_events_from_outline")
@DBOS.workflow()
async def create_events_from_outline(event_id: str) -> None:
    """The outline's dated events become confirmed deadlines, then mirror like any other."""
    created = await create_outline_events(event_id)
    log.info("outline_events_created", event_id=event_id, created=created)


# Their dates belong to past terms or to the worked problem, not to this course's deadlines.
UNDATED_KINDS = frozenset({"past_exam", "worked_example"})


@DBOS.step()
async def capture_material(event_id: str) -> str | None:
    """The material's dated passages become one text capture for its course, or nothing."""
    envelope = await load_event(event_id)
    indexed = envelope.payload_as(MaterialIndexed)
    if envelope.user_id is None:
        return None
    async with transaction() as db:
        material = await materials.material_text(db, envelope.user_id, indexed.material_id)
        if material is None or material.kind in UNDATED_KINDS:
            return None
        passages = dated_passages(material.chunks)
        if not passages:
            return None  # no model call for a material without dates
        capture = await service.capture_material(
            db,
            envelope.user_id,
            indexed.material_id,
            material.course_id,
            f'From the course material "{material.title}" ({material.kind}).\n\n{passages}',
        )
    return str(capture.id) if capture else None


@consumer("MaterialIndexed", name="capture.material_deadlines")
@DBOS.workflow()
async def material_deadlines(event_id: str) -> None:
    """Deadlines in an uploaded material go to review like any capture (M-21, PRD CAP-12)."""
    capture_id = await capture_material(event_id)
    log.info("material_captured", event_id=event_id, capture_id=capture_id)
