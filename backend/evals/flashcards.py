"""flashcards (AI.md 13): flashcard_maker on the style suite's topics, from the same passages,
scored on the raw batch (no em dash, every card cited, cloze cards with their gap, at most the
count asked for) and on how many cards the check keeps.

The style suite's long-note cases are skipped: cards have no length setting."""

import asyncio
from dataclasses import dataclass

from pydantic import BaseModel
from pydantic_evals import Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext
from pydantic_evals.reporting import EvaluationReport
from testcontainers.community.postgres import PostgresContainer

from evals import retrieval, style
from evals.style import Inputs
from studypilot.ai.run import run_unmetered
from studypilot.auth.schemas import StyleSettings
from studypilot.core.db import transaction
from studypilot.core.ids import new_id
from studypilot.courses.service import TopicBrief
from studypilot.learning import cards
from studypilot.learning.agents import flashcard_maker
from studypilot.learning.ai_schemas import FlashcardBatch
from studypilot.materials.models import NoteDetail
from studypilot.materials.service import numbered_passages, retrieve, topic_query


class Made(BaseModel):
    batch: FlashcardBatch
    passages: int  # how many the prompt gave


def score(made: Made) -> dict[str, bool | int]:
    drafted = made.batch.cards
    sides = [t for c in drafted for t in (c.front_md, c.back_md)]
    ids = [new_id() for _ in range(made.passages)]
    kept = cards.checked(made.batch, ids, [], limit=cards.COUNT, avoid_em_dashes=True)
    cited = [c for c in drafted if c.sources and all(1 <= n <= made.passages for n in c.sources)]
    return {
        "raw_no_em_dash": not any("—" in t for t in sides),
        "all_cited": len(cited) == len(drafted),
        "cloze_gaps": all(cards.BLANK in c.front_md for c in drafted if c.card_type == "cloze"),
        "within_count": len(drafted) <= cards.COUNT,
        "drafted": len(drafted),
        "kept": len(kept),
        "cloze": sum(c.card_type == "cloze" for c in drafted),
    }


@dataclass
class Checks(Evaluator[Inputs, Made, None]):
    def evaluate(self, ctx: EvaluatorContext[Inputs, Made, None]) -> dict[str, bool | int]:
        return score(ctx.output)


def dataset() -> Dataset[Inputs, Made, None]:
    cases = Dataset[Inputs, Made, None].from_file(style.CASES).cases
    short = [c for c in cases if c.inputs.detail == NoteDetail.short]
    return Dataset[Inputs, Made, None](name="flashcards", cases=short, evaluators=[Checks()])


async def run() -> EvaluationReport[Inputs, Made, None]:
    suite = dataset()
    lines = retrieval.CORPUS.read_text().splitlines()
    rows = [retrieval.ChunkRow.model_validate_json(line) for line in lines]
    with PostgresContainer(retrieval.PG_IMAGE, driver="asyncpg") as pg:
        retrieval.point_app_at(pg.get_connection_url())
        await asyncio.to_thread(retrieval.migrate)
        user_id, courses = await retrieval.load(rows)

        async def make(inputs: Inputs) -> Made:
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
                    limit=cards.PASSAGES,
                )
            passages = await numbered_passages(user_id, [h.chunk_id for h in hits])
            prompt = cards.card_prompt(topic, cards.COUNT, StyleSettings(), [], passages)
            batch = await run_unmetered(flashcard_maker, prompt, deps=None)
            return Made(batch=batch, passages=len(hits))

        return await suite.evaluate(make, max_concurrency=3)
