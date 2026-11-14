"""style (AI.md 13): note_writer on topics of the retrieval corpus's courses, scored on what the
user's style asks for (no em dashes, the length limit) and on citations. The raw draft is scored
as well as the checked note: code removes em dashes and cuts at the limit, so the raw scores show
how often it has to. Since v2 it searches the web too (M-25): a link counts as cited only when the
run read that page, and the counts of kept paragraphs citing the course and the web show whether
the course still comes first.

Passages come from the retrieval suite's corpus (evals/data/retrieval/corpus.jsonl), loaded into
a throwaway pgvector Postgres the same way, and retrieved for the topic as the app retrieves them.
The corpus has no topic tags, so retrieval runs without the topic filter."""

import asyncio
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel
from pydantic_evals import Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext
from pydantic_evals.reporting import EvaluationReport
from testcontainers.community.postgres import PostgresContainer

from evals import retrieval
from studypilot.ai.guardrails import no_cite_marks
from studypilot.ai.run import run_agent_unmetered, web_pages
from studypilot.auth.schemas import StyleSettings
from studypilot.core.db import transaction
from studypilot.core.ids import new_id
from studypilot.courses.service import TopicBrief
from studypilot.materials import notes
from studypilot.materials.agents import note_writer
from studypilot.materials.ai_schemas import NoteDraft
from studypilot.materials.models import NoteDetail
from studypilot.materials.service import retrieve, topic_query
from studypilot.materials.tagging import ChunkText

CASES = Path(__file__).parent / "datasets" / "style" / "cases.yaml"


class Inputs(BaseModel):
    course: str  # the course code
    topic: str
    description: str | None = None
    objectives: list[str] = []
    detail: NoteDetail = NoteDetail.short


class Written(BaseModel):
    draft: NoteDraft
    passages: int  # how many the prompt gave
    pages: dict[str, str] = {}  # the pages its searches and fetches returned


def score(detail: NoteDetail, written: Written) -> dict[str, bool | int]:
    limit = notes.WORDS[detail]
    raw = [p.text_md for p in written.draft.paragraphs]
    ids = [new_id() for _ in range(written.passages)]
    pages = written.pages
    cited = notes.checked(
        written.draft, ids, pages, own=False, limit=10**6, avoid_em_dashes=False
    ).paragraphs
    kept = notes.checked(
        written.draft, ids, pages, own=False, limit=limit, avoid_em_dashes=True
    ).paragraphs
    kept_words = sum(notes.words(p.text_md) for p in kept)
    return {
        "raw_no_em_dash": not any("—" in t for t in raw),
        "raw_no_cite_marks": all(no_cite_marks(t) == t for t in raw),
        "raw_within_limit": sum(notes.words(t) for t in raw) <= limit,
        "all_cited": len(cited) == len(raw),
        "no_em_dash": not any("—" in p.text_md for p in kept),
        "within_limit": kept_words <= limit,
        "words": sum(notes.words(t) for t in raw),
        "kept_words": kept_words,
        "pages_read": len(pages),
        "citing_course": sum(bool(p.chunk_ids) for p in kept),
        "citing_web": sum(bool(p.links) for p in kept),
    }


@dataclass
class Style(Evaluator[Inputs, Written, None]):
    def evaluate(self, ctx: EvaluatorContext[Inputs, Written, None]) -> dict[str, bool | int]:
        return score(ctx.inputs.detail, ctx.output)


def dataset() -> Dataset[Inputs, Written, None]:
    cases = Dataset[Inputs, Written, None].from_file(CASES).cases
    return Dataset[Inputs, Written, None](name="style", cases=cases, evaluators=[Style()])


async def run() -> EvaluationReport[Inputs, Written, None]:
    suite = dataset()
    lines = retrieval.CORPUS.read_text().splitlines()
    rows = [retrieval.ChunkRow.model_validate_json(line) for line in lines]
    with PostgresContainer(retrieval.PG_IMAGE, driver="asyncpg") as pg:
        retrieval.point_app_at(pg.get_connection_url())
        await asyncio.to_thread(retrieval.migrate)
        user_id, courses = await retrieval.load(rows)

        async def write(inputs: Inputs) -> Written:
            topic = TopicBrief(
                new_id(), inputs.topic, None, inputs.description, tuple(inputs.objectives)
            )
            async with transaction() as session:
                hits = await retrieve(
                    session,
                    user_id,
                    courses[inputs.course],
                    topic_query(topic),
                    exclude_active_assignments=True,
                    limit=notes.PASSAGES[inputs.detail],
                )
            passages = [
                ChunkText(h.material_title, h.page_no, h.slide_no, h.heading_path, h.text)
                for h in hits
            ]
            prompt = notes.note_prompt(topic, inputs.detail, StyleSettings(), passages)
            run = await run_agent_unmetered(note_writer, prompt, deps=None)
            pages = web_pages(run.all_messages())
            return Written(draft=run.output, passages=len(passages), pages=pages)

        return await suite.evaluate(write, max_concurrency=3)
