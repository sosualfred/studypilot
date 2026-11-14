"""Learning consumers: generated flashcards (AI.md 5)."""

import structlog
from dbos import DBOS

from studypilot.ai.run import failure_detail, failure_reason, run_structured
from studypilot.events import consumer, load_event
from studypilot.learning import cards
from studypilot.learning.agents import flashcard_maker
from studypilot.learning.ai_schemas import FlashcardBatch
from studypilot.learning.cards import CardsJob
from studypilot.learning.events import CardsRequested

log = structlog.get_logger("studypilot.learning")


@DBOS.step()
async def claim_cards(event_id: str) -> CardsJob | None:
    event = await load_event(event_id)
    if event.user_id is None:
        return None
    return await cards.claim(event.payload_as(CardsRequested).request_id, event.user_id)


@DBOS.step()  # DBOS records step outputs, not inputs, so passing the batch costs nothing
async def save_cards(job: CardsJob, batch: FlashcardBatch) -> int:
    return await cards.save(job, batch)


@DBOS.step()
async def fail_cards(job: CardsJob, reason: str) -> None:
    await cards.fail(job, reason)


@consumer("CardsRequested", name="learning.generate_cards", queue="llm")
@DBOS.workflow()
async def generate_cards(event_id: str) -> None:
    """flashcard_maker on the passages retrieved for the request, then the card check. A failed
    run marks the request failed, and the user can ask again."""
    job = await claim_cards(event_id)
    if job is None:
        return
    try:
        prompt = cards.card_prompt(job.topic, job.count, job.style, job.known, job.passages)
        batch = await run_structured(flashcard_maker, prompt, deps=None, user_id=job.user_id)
        made = await save_cards(job, batch)
    except Exception as e:  # DBOS cancellation is a BaseException and passes through
        log.warning(
            "cards_failed",
            request_id=str(job.request_id),
            error=type(e).__name__,
            detail=failure_detail(e),
        )
        return await fail_cards(job, failure_reason(e))
    log.info("cards_made", request_id=str(job.request_id), drafted=len(batch.cards), kept=made)
