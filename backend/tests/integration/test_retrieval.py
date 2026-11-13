"""Hybrid retrieval (M-07): vector and full-text lists fused by rank, filters and the search
endpoint. Chunks are inserted with chosen embeddings, and the query embedding is faked."""

from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from studypilot.ai.embeddings import DIMENSIONS
from studypilot.core.db import transaction
from studypilot.core.time import utc_now
from studypilot.courses.models import Course
from studypilot.materials import service
from studypilot.materials.ingest import CHUNK_KIND
from studypilot.materials.models import (
    AssignmentStatus,
    Chunk,
    ChunkKind,
    ChunkTopic,
    Material,
    MaterialKind,
    MaterialStatus,
    ParseMethod,
)

from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other


def vec(*leading: float) -> list[float]:
    return [*leading, *[0.0] * (DIMENSIONS - len(leading))]


@pytest.fixture(autouse=True)
def query_vector(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every query embeds as the first axis."""
    monkeypatch.setattr(service, "embed_query", lambda q: vec(1.0))


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


async def new_course(client: httpx.AsyncClient, csrf: dict[str, str], code: str) -> UUID:
    r = await client.post("/api/courses", json={"code": code, "term": "2026-fall"}, headers=csrf)
    assert r.status_code == 201, r.text
    return UUID(r.json()["id"])


async def add_material(
    course_id: UUID,
    kind: MaterialKind,
    *chunks: tuple[str, int | None, list[float]],
    title: str = "Deck",
    status: MaterialStatus = MaterialStatus.indexed,
    assignment_status: AssignmentStatus | None = None,
    archived: bool = False,
) -> list[UUID]:
    """A material and its chunks as (text, page, embedding); returns the chunk IDs."""
    async with transaction() as db:
        user_id = await db.scalar(select(Course.user_id).where(Course.id == course_id))
        assert user_id is not None
        material = Material(
            user_id=user_id,
            course_id=course_id,
            kind=kind,
            assignment_status=assignment_status,
            title=title,
            storage_key="k",
            mime="application/pdf",
            size_bytes=1,
            page_count=10,
            status=status,
            archived_at=utc_now() if archived else None,
        )
        db.add(material)
        await db.flush()
        rows = [
            Chunk(
                user_id=user_id,
                course_id=course_id,
                material_id=material.id,
                ordinal=i,
                kind=CHUNK_KIND.get(kind, ChunkKind.content),
                text=text,
                token_count=len(text.split()),
                page_no=page,
                parse_method=ParseMethod.docling,
                embedding=embedding,
            )
            for i, (text, page, embedding) in enumerate(chunks)
        ]
        db.add_all(rows)
        await db.flush()
        return [r.id for r in rows]


async def test_search_fuses_the_nearest_chunks_with_chunks_that_share_a_word(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    course = await new_course(client, csrf, "SOEN 6431")
    cost, principal, interest = await add_material(
        course,
        MaterialKind.lecture,
        ("Technical debt is the cost of rework later.", 1, vec(1.0)),
        ("Refactoring pays down the principal.", 2, vec(1.0, 1.0)),
        ("Interest is the extra effort each change costs.", 3, vec(0, 1.0)),
        title="Week 3: Technical debt",
    )
    path = f"/api/courses/{course}/search"
    r = await client.get(path, params={"q": "what is the interest"})
    assert r.status_code == 200, r.text
    hits = r.json()
    # Vectors rank cost, principal, interest; only interest has the word, so it leads.
    assert [h["chunk_id"] for h in hits] == [str(interest), str(cost), str(principal)]
    assert round(hits[0]["score"], 6) == 0.032266  # 3rd by vector, 1st by full text
    assert {k: hits[0][k] for k in ("material_title", "kind", "page_no", "slide_no")} == {
        "material_title": "Week 3: Technical debt",
        "kind": "content",
        "page_no": 3,
        "slide_no": None,
    }
    assert hits[0]["text"].startswith("Interest is the extra effort")
    # Any one of the words matches: no chunk has both, yet both pass principal.
    r = await client.get(path, params={"q": "rework interest"})
    assert [h["chunk_id"] for h in r.json()] == [str(cost), str(interest), str(principal)]


async def test_filters_leave_out_what_retrieval_must_not_return(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    course = await new_course(client, csrf, "SOEN 6431")
    other = await new_course(client, csrf, "SOEN 6441")
    [lecture] = await add_material(course, MaterialKind.lecture, ("Slicing", 1, vec(1.0)))
    [active] = await add_material(
        course,
        MaterialKind.assignment,
        ("Assignment 2: slice this program", 1, vec(1.0)),
        assignment_status=AssignmentStatus.active,
    )
    [submitted] = await add_material(
        course,
        MaterialKind.assignment,
        ("Assignment 1: slice that program", 1, vec(1.0)),
        assignment_status=AssignmentStatus.submitted,
    )
    await add_material(course, MaterialKind.lecture, ("Archived", 1, vec(1.0)), archived=True)
    await add_material(
        course, MaterialKind.lecture, ("Still read", 1, vec(1.0)), status=MaterialStatus.ingesting
    )
    await add_material(other, MaterialKind.lecture, ("Another course", 1, vec(1.0)))
    r = await client.post(
        f"/api/courses/{course}/topics", json={"topics": [{"name": "Slicing"}]}, headers=csrf
    )
    assert r.status_code == 201, r.text
    topic = UUID(r.json()[0]["id"])

    async with transaction() as db:
        user_id = await db.scalar(select(Course.user_id).where(Course.id == course))
        assert user_id is not None
        db.add(ChunkTopic(chunk_id=submitted, topic_id=topic, user_id=user_id, score=1.0))
        await db.flush()

        async def ids(**filters: Any) -> set[UUID]:
            hits = await service.retrieve(db, user_id, course, "slice", **filters)
            return {h.chunk_id for h in hits}

        assert await ids() == {lecture, active, submitted}
        assert await ids(exclude_active_assignments=True) == {lecture, submitted}
        assert await ids(kinds=[ChunkKind.assignment]) == {active, submitted}
        assert await ids(topic_ids=[topic]) == {submitted}


async def test_search_needs_a_signed_in_owner_and_a_query(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle
) -> None:
    course = await new_course(client, csrf, "SOEN 6431")
    path = f"/api/courses/{course}/search"
    for q in ("", "   ", "x" * 501):
        assert (await client.get(path, params={"q": q})).status_code == 422
    assert (await client.get(path)).status_code == 422
    async with new_client() as anonymous:
        assert (await anonymous.get(path, params={"q": "debt"})).status_code == 401
    async with new_client() as other:
        await sign_in_other(other, fake_google)
        r = await other.get(path, params={"q": "debt"})
        assert r.status_code == 404
        assert r.headers["content-type"] == "application/problem+json"
