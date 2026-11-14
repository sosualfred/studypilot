"""Practice consumers: generating and verifying a question (AI.md 7.5)."""

import asyncio
from uuid import UUID

import structlog
from dbos import DBOS

from studypilot.ai.embeddings import embed_passages, isolated
from studypilot.ai.run import failure_detail, failure_reason, run_structured
from studypilot.events import consumer, load_event
from studypilot.materials import service as materials
from studypilot.practice import questions
from studypilot.practice.agents import blind_solver, key_checker, question_generator
from studypilot.practice.events import QuestionRequested
from studypilot.practice.novelty import GateResult
from studypilot.practice.questions import Candidate, QuestionJob, Verified

log = structlog.get_logger("studypilot.practice")


@DBOS.step()
async def claim_question(event_id: str) -> QuestionJob | None:
    event = await load_event(event_id)
    if event.user_id is None:
        return None
    return await questions.claim(event.payload_as(QuestionRequested).request_id, event.user_id)


@DBOS.step()
async def embed_question(text: str) -> list[float]:
    """In a process of its own: the worker never keeps the embedder loaded (M-08)."""
    [vector] = await asyncio.to_thread(isolated, embed_passages, [text])
    return vector


@DBOS.step()
async def check_novelty(job: QuestionJob, cand: Candidate, vector: list[float]) -> GateResult:
    return await questions.gate(job, cand, vector)


@DBOS.step()
async def cited_passages(job: QuestionJob, cand: Candidate) -> str:
    """The passages the candidate cites, and the student's notes when it relies on them."""
    passages = await materials.numbered_passages(job.user_id, cand.chunk_ids)
    return questions.sources_text(passages, job.notes if cand.notes else "")


@DBOS.step()  # DBOS records step outputs, not inputs, so passing the question costs nothing
async def save_question(job: QuestionJob, done: Verified) -> UUID | None:
    return await questions.save(job, done)


@DBOS.step()
async def fail_question(job: QuestionJob, reason: str) -> None:
    await questions.fail(job, reason)


async def make_question(job: QuestionJob) -> str:
    """Draft, gate and verify until a question is stored or the request fails; returns how it
    ended. A draft that fails the gate gets one retry naming the setup not to reuse; one that
    fails verification gets one regeneration, and a second failure is stored quarantined."""
    # ponytail: two requests on one topic that run at once cannot see each other in the gate
    # (seen live: two lambda questions on one setup). M-11, which generates in batches, should
    # generate a topic's questions one after another, or list the batch's stems in `avoid`.
    avoid: list[str] = []  # setups the next draft must not reuse
    rejected: list[str] = []  # why verification rejected the last draft
    earlier: list[list[str]] = []
    retry_novelty = regenerate = True
    while True:
        prompt = questions.question_prompt(job, avoid, rejected)
        draft = await run_structured(question_generator, prompt, deps=None, user_id=job.user_id)
        cand = questions.candidate(draft, job)
        if cand is None:
            await fail_question(job, "invalid_output")
            return "invalid_output"
        vector = await embed_question(cand.text)
        gate = await check_novelty(job, cand, vector)
        if not gate.passed:
            log.info("question_not_novel", request_id=str(job.request_id), reasons=gate.reasons)
            earlier.append(list(gate.reasons))
            if retry_novelty and gate.offending:
                retry_novelty = False
                avoid.append(gate.offending)
                continue
            await fail_question(job, "not_novel")
            return "not_novel"
        passages = await cited_passages(job, cand)
        solve = questions.solver_prompt(job.format, cand, passages)
        solution = await run_structured(blind_solver, solve, deps=None, user_id=job.user_id)
        match = questions.compare(job.format, cand.key, solution)
        check = None
        if match is None:
            prompt = questions.checker_prompt(job.format, cand, solution, passages)
            check = await run_structured(key_checker, prompt, deps=None, user_id=job.user_id)
        failed = questions.reasons(match, solution, check)
        if failed and regenerate:
            log.info("question_rejected", request_id=str(job.request_id), reasons=failed)
            regenerate = False
            earlier.append(failed)
            avoid.append(cand.item.stem_md)
            rejected = failed
            continue
        done = Verified(cand, vector, gate, solution, check, failed, earlier)
        await save_question(job, done)
        return "quarantined" if failed else "active"


@consumer("QuestionRequested", name="practice.generate_question", queue="llm")
@DBOS.workflow()
async def generate_question(event_id: str) -> None:
    """A question on the request's passages, gated and blind-verified. A failed run marks the
    request failed, and the user can ask again."""
    job = await claim_question(event_id)
    if job is None:
        return
    try:
        outcome = await make_question(job)
    except Exception as e:  # DBOS cancellation is a BaseException and passes through
        log.warning(
            "question_failed",
            request_id=str(job.request_id),
            error=type(e).__name__,
            detail=failure_detail(e),
        )
        return await fail_question(job, failure_reason(e))
    log.info("question_made", request_id=str(job.request_id), outcome=outcome)
