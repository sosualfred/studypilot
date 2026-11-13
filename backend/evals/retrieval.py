"""retrieval (AI.md 13): materials.service.retrieve on a snapshot of real course materials, scored
by recall@8 on labeled questions. Local only: FastEmbed embeds the corpus and the queries, and a
throwaway pgvector Postgres (Docker) holds the index. No model API is called.

The corpus is evals/data/retrieval/corpus.jsonl (git-ignored, `just evals-sync`), the chunks of
some courses as the app indexed them, page transcripts included. Refresh it from the dev
database after re-ingesting there:
    cd backend && uv run --env-file ../.env python -m evals.retrieval snapshot "SOEN 6431" ...
Questions label pages, not chunks, so they survive a refresh while the pages stay the same."""

import asyncio
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from alembic import command
from alembic.config import Config
from pydantic import BaseModel
from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext
from pydantic_evals.reporting import EvaluationReport
from sqlalchemy import select
from testcontainers.community.postgres import PostgresContainer

import studypilot.models  # noqa: F401  # FK targets must be on Base.metadata before any flush
from studypilot.ai.embeddings import embed_passages
from studypilot.auth.models import User
from studypilot.core import config, db
from studypilot.core.db import transaction
from studypilot.courses.models import Course
from studypilot.courses.schemas import CourseIn
from studypilot.courses.service import create_course
from studypilot.materials.models import (
    AssignmentStatus,
    Chunk,
    ChunkKind,
    Material,
    MaterialKind,
    MaterialStatus,
    ParseMethod,
)
from studypilot.materials.service import retrieve

HERE = Path(__file__).parent
CORPUS = HERE / "data" / "retrieval" / "corpus.jsonl"
CASES = HERE / "datasets" / "retrieval" / "cases.yaml"
ALEMBIC_INI = HERE.parent / "alembic.ini"
# Same image as infra/compose.dev.yml.
PG_IMAGE = (
    "pgvector/pgvector:pg17-trixie"
    "@sha256:01215e09bd4bd582d20230e025b6c971deeeffee49ceef1aae167e839cb62a7e"
)


class Inputs(BaseModel):
    course: str  # the course code
    query: str


class Page(BaseModel):
    material: str  # the material's title
    page: int | None  # the page, or the slide of a PPTX


class ChunkRow(BaseModel):
    """One line of corpus.jsonl: a chunk with its course and material."""

    course: str
    material: str
    material_kind: MaterialKind
    assignment_status: AssignmentStatus | None
    ordinal: int
    kind: ChunkKind
    text: str
    token_count: int
    page_no: int | None
    slide_no: int | None
    heading_path: list[str]
    parse_method: ParseMethod


def score(expected: list[Page], found: list[Page]) -> dict[str, float]:
    """recall@8 is 1 when any gold page is among the hits; rr is 1 over the first one's rank."""
    ranks = [rank for rank, page in enumerate(found, 1) if page in expected]
    return {"recall@8": float(bool(ranks)), "rr": 1 / ranks[0] if ranks else 0.0}


@dataclass
class Recall(Evaluator[Inputs, list[Page], None]):
    def evaluate(self, ctx: EvaluatorContext[Inputs, list[Page], None]) -> dict[str, float]:
        return score(ctx.expected_output or [], ctx.output)


def dataset(
    cases: list[Case[Inputs, list[Page], None]] | None = None,
) -> Dataset[Inputs, list[Page], None]:
    """The suite with its evaluator; the cases come from cases.yaml unless given."""
    if cases is None:
        cases = Dataset[Inputs, list[Page], None].from_file(CASES).cases
    return Dataset[Inputs, list[Page], None](name="retrieval", cases=cases, evaluators=[Recall()])


def check_labels(cases: list[Case[Inputs, list[Page], None]], rows: list[ChunkRow]) -> None:
    """Every gold page must exist in the corpus, or its case could never pass."""
    pages = {(r.course, r.material, r.page_no or r.slide_no) for r in rows}
    missing = [
        f"{c.name}: {p.material} p. {p.page}"
        for c in cases
        for p in c.expected_output or []
        if (c.inputs.course, p.material, p.page) not in pages
    ]
    if missing:
        raise ValueError("Gold pages not in the corpus:\n" + "\n".join(missing))


def point_app_at(url: str) -> None:
    """App code (transaction(), Alembic) uses this database from here on."""
    os.environ["SP_DATABASE_URL"] = url
    for cached in (config.get_settings, db.get_engine, db.get_sessionmaker):
        cached.cache_clear()


def migrate() -> None:
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes.update(configure_logger=False)
    command.upgrade(cfg, "head")


async def load(rows: list[ChunkRow]) -> tuple[UUID, dict[str, UUID]]:
    """The corpus as one user's courses, materials and chunks, embedded as ingestion embeds them.
    Returns the user and the course IDs by code."""
    vectors = await asyncio.to_thread(embed_passages, [r.text for r in rows])
    async with transaction() as session:
        user = User(email="retrieval-eval@example.test")
        session.add(user)
    courses: dict[str, UUID] = {}
    for code in dict.fromkeys(r.course for r in rows):
        async with db.get_sessionmaker()() as session:
            course = await create_course(session, user.id, CourseIn(code=code, term="2026-fall"))
            courses[code] = course.id
    async with transaction() as session:
        materials: dict[tuple[str, str], Material] = {}
        for row, vector in zip(rows, vectors, strict=True):
            material = materials.get((row.course, row.material))
            if material is None:
                material = Material(
                    user_id=user.id,
                    course_id=courses[row.course],
                    kind=row.material_kind,
                    assignment_status=row.assignment_status,
                    title=row.material,
                    storage_key="-",
                    mime="-",
                    size_bytes=0,
                    status=MaterialStatus.indexed,
                )
                materials[row.course, row.material] = material
                session.add(material)
                await session.flush()
            session.add(
                Chunk(
                    user_id=user.id,
                    course_id=material.course_id,
                    material_id=material.id,
                    embedding=vector,
                    **row.model_dump(
                        exclude={"course", "material", "material_kind", "assignment_status"}
                    ),
                )
            )
    return user.id, courses


async def run() -> EvaluationReport[Inputs, list[Page], None]:
    suite = dataset()
    rows = [ChunkRow.model_validate_json(line) for line in CORPUS.read_text().splitlines()]
    check_labels(suite.cases, rows)
    with PostgresContainer(PG_IMAGE, driver="asyncpg") as pg:
        point_app_at(pg.get_connection_url())
        await asyncio.to_thread(migrate)  # Alembic's env runs its own event loop
        user_id, courses = await load(rows)

        async def search(inputs: Inputs) -> list[Page]:
            async with transaction() as session:
                hits = await retrieve(session, user_id, courses[inputs.course], inputs.query)
            return [Page(material=h.material_title, page=h.page_no or h.slide_no) for h in hits]

        return await suite.evaluate(search, max_concurrency=4)


async def snapshot(codes: list[str]) -> None:
    """corpus.jsonl from these courses' indexed, unarchived materials in the database that
    SP_DATABASE_URL names (the dev one)."""
    async with transaction() as session:
        result = await session.execute(
            select(Course.user_id, Course.code, Material, Chunk)
            .join(Material, Material.id == Chunk.material_id)
            .join(Course, Course.id == Chunk.course_id)
            .where(
                Course.code.in_(codes),
                Material.status == MaterialStatus.indexed,
                Material.archived_at.is_(None),
            )
            .order_by(Course.code, Material.created_at, Chunk.ordinal)
        )
        found = result.all()
    if len({user for user, *_ in found}) > 1:
        raise ValueError("Those course codes belong to more than one user.")
    lines = [
        ChunkRow(
            course=code,
            material=material.title,
            material_kind=material.kind,
            assignment_status=material.assignment_status,
            ordinal=chunk.ordinal,
            kind=chunk.kind,
            text=chunk.text,
            token_count=chunk.token_count,
            page_no=chunk.page_no,
            slide_no=chunk.slide_no,
            heading_path=chunk.heading_path,
            parse_method=chunk.parse_method,
        ).model_dump_json()
        for _, code, material, chunk in found
    ]
    CORPUS.parent.mkdir(parents=True, exist_ok=True)
    CORPUS.write_text("".join(f"{line}\n" for line in lines))
    print(f"{len(lines)} chunks written to {CORPUS}")


if __name__ == "__main__":
    if sys.argv[1:2] != ["snapshot"] or not sys.argv[2:]:
        sys.exit('Usage: python -m evals.retrieval snapshot "SOEN 6431" ["SOEN 6441" ...]')
    asyncio.run(snapshot(sys.argv[2:]))
