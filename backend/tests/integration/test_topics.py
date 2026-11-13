"""Topics and tagging (M-06): topic CRUD, tagging at ingestion and when topics are added,
coverage and suggestions. Offline: a fake stands in for run_structured, as in test_ingest."""

from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from studypilot.core.db import transaction
from studypilot.core.errors import BudgetExhausted
from studypilot.materials import consumers, ingest, service
from studypilot.materials.ai_schemas import (
    ChunkTagBatch,
    ChunkTags,
    ProposedTopic,
    TopicFit,
    TopicProposal,
)
from studypilot.materials.models import ChunkTopic
from studypilot.storage import base as storage_base
from studypilot.storage.local import LocalStorage

from .events_harness import assert_emitted, assert_not_emitted, drain
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other
from .test_ingest import NOTES, chunks_of, fake_embed

pytestmark = pytest.mark.usefixtures("dbos_worker")


class FakeModel:
    """Stands in for run_structured: returns (or raises) the queued outputs, records prompts."""

    def __init__(self) -> None:
        self.outputs: list[Any] = []
        self.prompts: list[str] = []

    async def __call__(self, agent: object, prompt: str, **_: object) -> Any:
        self.prompts.append(prompt)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return output


@pytest.fixture
async def model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeModel:
    await drain()  # events earlier modules left in the outbox must not take this test's outputs
    local = LocalStorage(tmp_path)
    monkeypatch.setattr(storage_base, "get_storage", lambda: local)
    monkeypatch.setattr(ingest, "embed_passages", fake_embed)
    monkeypatch.setattr(ingest, "count_tokens", lambda text: len(text.split()))
    monkeypatch.setattr(ingest, "isolated", lambda fn, *args: fn(*args))
    fake = FakeModel()
    monkeypatch.setattr(consumers, "run_structured", fake)
    monkeypatch.setattr(service, "run_structured", fake)
    return fake


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


async def new_course(client: httpx.AsyncClient, csrf: dict[str, str]) -> str:
    r = await client.post(
        "/api/courses", json={"code": "SOEN 6431", "term": "2026-fall"}, headers=csrf
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def add_topics(
    client: httpx.AsyncClient, csrf: dict[str, str], course: str, *topics: dict[str, Any]
) -> list[dict[str, Any]]:
    r = await client.post(f"/api/courses/{course}/topics", json={"topics": topics}, headers=csrf)
    assert r.status_code == 201, r.text
    return r.json()


async def upload_notes(client: httpx.AsyncClient, csrf: dict[str, str], course: str) -> str:
    r = await client.post(
        f"/api/courses/{course}/materials",
        files={"file": ("week2.md", NOTES, "text/markdown")},
        data={"kind": "notes"},
        headers=csrf,
    )
    assert r.status_code == 202, r.text
    return r.json()["id"]


async def tags_of(material_id: str) -> list[tuple[UUID, float]]:
    ids = [c.id for c in await chunks_of(material_id)]
    async with transaction() as db:
        rows = await db.scalars(select(ChunkTopic).where(ChunkTopic.chunk_id.in_(ids)))
        return sorted((r.topic_id, r.score) for r in rows)


def tagged(*fits: tuple[int, str, Literal["main", "partial"]]) -> ChunkTagBatch:
    """One topic for each listed chunk number."""
    return ChunkTagBatch(
        chunks=[ChunkTags(chunk=c, topics=[TopicFit(topic=t, fit=f)]) for c, t, f in fits]
    )


async def test_topics_are_created_listed_edited_and_deleted(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course = await new_course(client, csrf)
    slicing, debt = await add_topics(
        client,
        csrf,
        course,
        {"name": " Program slicing ", "week": 5, "objectives": ["Slice a program"]},
        {"name": "Technical debt", "week": 3},
    )
    assert (slicing["name"], slicing["source"], slicing["objectives"]) == (
        "Program slicing",
        "manual",
        ["Slice a program"],
    )
    await assert_emitted(
        "TopicsUpdated", course_id=course, added=["Program slicing", "Technical debt"]
    )
    url = f"/api/courses/{course}/topics"
    assert [t["name"] for t in (await client.get(url)).json()] == [
        "Technical debt",
        "Program slicing",
    ]

    r = await client.post(
        url,
        json={
            "topics": [{"name": "TECHNICAL DEBT"}, {"name": "Refactoring"}, {"name": "refactoring"}]
        },
        headers=csrf,
    )
    assert r.status_code == 422
    assert [e["field"] for e in r.json()["errors"]] == ["topics.0.name", "topics.2.name"]

    topic = f"/api/topics/{debt['id']}"
    r = await client.patch(
        topic,
        json={"name": "Debt", "description": "Borrowed time.", "objectives": ["Explain interest"]},
        headers=csrf,
    )
    assert (r.status_code, r.json()["name"], r.json()["objectives"]) == (
        200,
        "Debt",
        ["Explain interest"],
    )
    await assert_emitted("TopicsUpdated", course_id=course, renamed=[["Technical debt", "Debt"]])
    r = await client.patch(topic, json={"week": None, "objectives": []}, headers=csrf)
    assert (r.json()["week"], r.json()["objectives"], r.json()["description"]) == (
        None,
        [],
        "Borrowed time.",
    )
    for body in ({"name": "program SLICING"}, {"name": None}):
        r = await client.patch(topic, json=body, headers=csrf)
        assert (r.status_code, r.json()["errors"][0]["field"]) == (422, "name")

    assert (await client.delete(topic, headers=csrf)).status_code == 204
    await assert_emitted("TopicsUpdated", course_id=course, removed=["Debt"])
    assert [t["name"] for t in (await client.get(url)).json()] == ["Program slicing"]
    assert (await client.patch(topic, json={"week": 1}, headers=csrf)).status_code == 404
    await drain()  # the retag finds no chunks to tag
    assert model.prompts == []


async def test_topics_are_scoped_and_need_csrf(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle, model: FakeModel
) -> None:
    course = await new_course(client, csrf)
    [topic] = await add_topics(client, csrf, course, {"name": "Slicing"})
    url, one = f"/api/courses/{course}/topics", f"/api/topics/{topic['id']}"
    assert (await client.post(url, json={"topics": [{"name": "X"}]})).status_code == 403
    assert (await client.patch(one, json={"week": 1})).status_code == 403
    assert (await client.delete(one)).status_code == 403
    assert (await client.post(f"{url}:suggest")).status_code == 403
    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        assert (await other.get(url)).status_code == 404
        assert (
            await other.post(url, json={"topics": [{"name": "X"}]}, headers=other_csrf)
        ).status_code == 404
        assert (await other.patch(one, json={"week": 1}, headers=other_csrf)).status_code == 404
        assert (await other.delete(one, headers=other_csrf)).status_code == 404
        assert (await other.post(f"{url}:suggest", headers=other_csrf)).status_code == 404
        assert (await other.get(f"/api/courses/{course}/topic-coverage")).status_code == 404
    await drain()


async def test_ingestion_tags_chunks_with_the_courses_topics_only(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course = await new_course(client, csrf)
    [slicing, _] = await add_topics(
        client, csrf, course, {"name": "Program slicing", "week": 2}, {"name": "Testing"}
    )
    await drain()  # no chunks yet, so no model call
    model.outputs.append(tagged((1, "T1", "main"), (1, "T7", "main"), (2, "T2", "main")))
    material = await upload_notes(client, csrf, course)
    await drain()

    [prompt] = model.prompts
    assert "T1: Program slicing (week 2).\nT2: Testing." in prompt
    assert "[C1] week2 · Week 2\n" in prompt
    assert await tags_of(material) == [(UUID(slicing["id"]), 1.0)]  # T7 and chunk 2 do not exist
    await assert_emitted("MaterialIndexed", material_id=material, topic_ids=[slicing["id"]])
    coverage = (await client.get(f"/api/courses/{course}/topic-coverage")).json()
    assert coverage == {
        "chunk_count": 1,
        "tagged_count": 1,
        "topics": [{"topic_id": slicing["id"], "chunk_count": 1}],
        "untagged": [],
    }

    assert (await client.delete(f"/api/topics/{slicing['id']}", headers=csrf)).status_code == 204
    assert await tags_of(material) == []  # the tags go with the topic
    await drain()


async def test_topics_added_later_tag_the_courses_chunks(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course = await new_course(client, csrf)
    material = await upload_notes(client, csrf, course)
    await drain()
    assert model.prompts == []  # no topics: nothing to tag against
    await assert_emitted("MaterialIndexed", material_id=material, topic_ids=[])
    coverage = (await client.get(f"/api/courses/{course}/topic-coverage")).json()
    [chunk] = await chunks_of(material)
    assert (coverage["chunk_count"], coverage["tagged_count"], coverage["topics"]) == (1, 0, [])
    assert coverage["untagged"] == [
        {
            "id": str(chunk.id),
            "material_id": material,
            "material_title": "week2",
            "page_no": None,
            "slide_no": None,
            "heading_path": ["Week 2"],
            "preview": chunk.text[:200],
        }
    ]

    model.outputs.append(tagged((1, "T1", "partial")))
    [slicing] = await add_topics(client, csrf, course, {"name": "Program slicing"})
    await drain()
    assert "T1: Program slicing." in model.prompts[-1]
    assert await tags_of(material) == [(UUID(slicing["id"]), 0.5)]
    await assert_emitted("ChunksTagged", course_id=course, topic_ids=[slicing["id"]], chunk_count=1)

    model.outputs.append(tagged())  # the next topic fits nothing
    [testing] = await add_topics(client, csrf, course, {"name": "Testing"})
    await drain()
    assert model.prompts[-1].startswith("Topics\nT1: Testing.\n\n")  # only the new topic
    await assert_emitted("ChunksTagged", topic_ids=[testing["id"]], chunk_count=0)
    assert await tags_of(material) == [(UUID(slicing["id"]), 0.5)]


async def test_a_batch_the_model_cannot_tag_stays_untagged(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course = await new_course(client, csrf)
    await add_topics(client, csrf, course, {"name": "Program slicing"})
    await drain()
    model.outputs.append(BudgetExhausted("ingest"))
    material = await upload_notes(client, csrf, course)
    await drain()
    assert (await client.get(f"/api/materials/{material}")).json()["status"] == "indexed"
    coverage = (await client.get(f"/api/courses/{course}/topic-coverage")).json()
    assert (coverage["tagged_count"], len(coverage["untagged"])) == (0, 1)


async def test_a_retry_replaces_the_chunks_a_failed_attempt_left(
    client: httpx.AsyncClient,
    csrf: dict[str, str],
    model: FakeModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def broken(*_: object) -> list[UUID]:
        raise RuntimeError("database gone")

    finish = ingest.finish
    monkeypatch.setattr(ingest, "finish", broken)
    course = await new_course(client, csrf)
    material = await upload_notes(client, csrf, course)
    await drain()
    assert (await client.get(f"/api/materials/{material}")).json()["status"] == "failed"
    assert len(await chunks_of(material)) == 1  # stored before the failure

    monkeypatch.setattr(ingest, "finish", finish)
    assert (await client.post(f"/api/materials/{material}/retry", headers=csrf)).status_code == 202
    await drain()
    assert (await client.get(f"/api/materials/{material}")).json()["status"] == "indexed"
    assert [c.ordinal for c in await chunks_of(material)] == [0]


async def test_topics_are_suggested_from_the_material_headings(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course = await new_course(client, csrf)
    url = f"/api/courses/{course}/topics:suggest"
    r = await client.post(url, headers=csrf)
    assert (r.status_code, r.json()["title"]) == (409, "Conflict")  # nothing indexed yet

    await upload_notes(client, csrf, course)
    await drain()
    model.outputs.append(tagged())
    await add_topics(client, csrf, course, {"name": "Program slicing"})
    await drain()
    model.outputs.append(
        TopicProposal(
            topics=[
                ProposedTopic(name="program slicing"),  # the course has it
                ProposedTopic(name="Static slicing", week=2, objectives=["Compute a static slice"]),
            ]
        )
    )
    r = await client.post(url, headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json() == {
        "topics": [
            {
                "name": "Static slicing",
                "week": 2,
                "description": None,
                "objectives": ["Compute a static slice"],
            }
        ]
    }
    prompt = model.prompts[-1]
    assert prompt.startswith("The course already has these topics: Program slicing.")
    assert "week2 (notes)\n- Week 2\n</untrusted_source>" in prompt
    await assert_not_emitted("TopicsUpdated", course_id=course, added=["Static slicing"])

    model.outputs.append(BudgetExhausted("ingest"))
    assert (await client.post(url, headers=csrf)).status_code == 402
    model.outputs.append(RuntimeError("model down"))
    r = await client.post(url, headers=csrf)
    assert (r.status_code, r.json()["code"]) == (503, "upstream_unavailable")
