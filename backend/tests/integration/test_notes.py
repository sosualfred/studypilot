"""Topic notes (M-08): retrieval when asked, the workflow, the citation check, the notes API and
cited PDF pages rendered on demand. Offline: a fake stands in for run_structured, and the query
embedding is faked."""

from pathlib import Path
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from studypilot.core.db import transaction
from studypilot.core.errors import BudgetExhausted
from studypilot.courses.models import Course, Topic
from studypilot.materials import consumers, service
from studypilot.materials.ai_schemas import NoteDraft, NoteParagraph
from studypilot.materials.models import (
    AssignmentStatus,
    ChunkTopic,
    Material,
    MaterialKind,
    MaterialStatus,
)
from studypilot.storage import base as storage_base
from studypilot.storage.local import LocalStorage

from .events_harness import assert_emitted, drain
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other
from .test_ingest import two_page_pdf
from .test_retrieval import add_material, vec
from .test_topics import FakeModel

pytestmark = pytest.mark.usefixtures("dbos_worker")


@pytest.fixture
async def model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeModel:
    await drain()  # events earlier modules left in the outbox must not take this test's outputs
    local = LocalStorage(tmp_path)
    monkeypatch.setattr(storage_base, "get_storage", lambda: local)
    monkeypatch.setattr(service, "embed_query", lambda q: vec(1.0))
    fake = FakeModel()
    monkeypatch.setattr(consumers, "run_structured", fake)
    return fake


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


async def course_with_topics(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> tuple[UUID, UUID, UUID]:
    """A course with the topics Technical debt and Testing; returns (course, debt, testing)."""
    r = await client.post(
        "/api/courses", json={"code": "SOEN 6431", "term": "2026-fall"}, headers=csrf
    )
    assert r.status_code == 201, r.text
    course = UUID(r.json()["id"])
    topics = [
        {"name": "Technical debt", "objectives": ["Define technical debt"]},
        {"name": "Testing"},
    ]
    r = await client.post(f"/api/courses/{course}/topics", json={"topics": topics}, headers=csrf)
    assert r.status_code == 201, r.text
    debt, testing = (UUID(t["id"]) for t in r.json())
    await drain()  # the retag finds no chunks yet, so it calls no model
    return course, debt, testing


async def tag(topic_id: UUID, *chunk_ids: UUID) -> None:
    async with transaction() as db:
        user_id = await db.scalar(select(Topic.user_id).where(Topic.id == topic_id))
        assert user_id is not None
        db.add_all(
            ChunkTopic(chunk_id=c, topic_id=topic_id, user_id=user_id, score=1.0) for c in chunk_ids
        )


def draft(*paragraphs: tuple[str, list[int]]) -> NoteDraft:
    return NoteDraft(paragraphs=[NoteParagraph(text_md=t, sources=s) for t, s in paragraphs])


async def generate(
    client: httpx.AsyncClient, csrf: dict[str, str], topic: UUID, detail: str = "short"
) -> dict[str, object]:
    r = await client.post(
        f"/api/topics/{topic}/notes:generate", json={"detail": detail}, headers=csrf
    )
    assert r.status_code == 202, r.text
    return r.json()


async def test_notes_are_written_from_the_topics_passages_and_checked(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course, debt, testing = await course_with_topics(client, csrf)
    cost, interest, tests = await add_material(
        course,
        MaterialKind.lecture,
        ("Technical debt is the cost of rework later.", 1, vec(1.0)),
        ("Interest is the extra effort each change costs.", 2, vec(1.0, 1.0)),
        ("Unit tests check one unit.", 3, vec(1.0)),
        title="Week 3",
    )
    [active] = await add_material(
        course,
        MaterialKind.assignment,
        ("Assignment 2: measure the debt of this program.", 1, vec(1.0)),
        assignment_status=AssignmentStatus.active,
    )
    await tag(debt, cost, interest, active)
    await tag(testing, tests)

    model.outputs = [
        draft(
            ("Debt — the cost of rework later.", [1, 2]),
            ("An uncited claim.", []),
            ("Cites a passage it was not given.", [3]),
            ("Interest grows with each change.", [2]),
        )
    ]
    note = await generate(client, csrf, debt)
    assert (note["detail"], note["status"], note["paragraphs"]) == ("short", "writing", [])
    await assert_emitted("NotesRequested", request_id=note["id"], topic_id=str(debt))
    await drain()
    await assert_emitted("NotesGenerated", note_id=note["id"], topic_id=str(debt))

    # Only the topic's passages, the active assignment left out, nearest first.
    [prompt] = model.prompts
    assert "Topic: Technical debt\nObjective: Define technical debt\n" in prompt
    assert "[C1] Week 3 · page 1\nTechnical debt is the cost" in prompt
    assert "[C2] Week 3 · page 2\nInterest is the extra effort" in prompt
    assert "[C3]" not in prompt
    assert "Assignment 2" not in prompt
    assert "Unit tests" not in prompt

    r = await client.get(f"/api/topics/{debt}/notes")
    assert r.status_code == 200, r.text
    [shown] = r.json()["notes"]
    assert (shown["id"], shown["status"]) == (note["id"], "ready")
    assert shown["paragraphs"] == [
        {"text_md": "Debt, the cost of rework later.", "chunk_ids": [str(cost), str(interest)]},
        {"text_md": "Interest grows with each change.", "chunk_ids": [str(interest)]},
    ]
    citations = r.json()["citations"]
    assert [c["chunk_id"] for c in citations] == [str(cost), str(interest)]
    assert {k: citations[0][k] for k in ("material_title", "mime", "page_no", "slide_no")} == {
        "material_title": "Week 3",
        "mime": "application/pdf",
        "page_no": 1,
        "slide_no": None,
    }
    assert citations[0]["text"] == "Technical debt is the cost of rework later."


async def test_more_detail_and_a_failed_rewrite_keep_the_ready_notes_shown(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course, debt, _ = await course_with_topics(client, csrf)
    chunks = await add_material(
        course, MaterialKind.lecture, ("Technical debt is rework.", 1, vec(1.0))
    )
    await tag(debt, *chunks)
    model.outputs = [
        draft(("Short.", [1])),
        draft(("Long.", [1])),
        BudgetExhausted("notes"),
        draft(("No source.", [])),
    ]
    short = await generate(client, csrf, debt)
    await drain()
    long = await generate(client, csrf, debt, "long")
    await drain()
    assert "At most 250 words" in model.prompts[0]
    assert "At most 600 words" in model.prompts[1]

    failed = await generate(client, csrf, debt)
    await drain()
    await assert_emitted("NotesFailed", note_id=failed["id"], reason_code="budget_exhausted")
    r = await client.get(f"/api/topics/{debt}/notes")
    notes = r.json()["notes"]
    assert [(n["id"], n["detail"], n["status"]) for n in notes] == [
        (failed["id"], "short", "failed"),
        (long["id"], "long", "ready"),
        (short["id"], "short", "ready"),
    ]
    assert notes[0]["error_code"] == "budget_exhausted"
    assert notes[1]["paragraphs"][0]["text_md"] == "Long."

    # A draft with no cited paragraph left is invalid output.
    uncited = await generate(client, csrf, debt)
    await drain()
    await assert_emitted("NotesFailed", note_id=uncited["id"], reason_code="invalid_output")


async def test_notes_need_material_and_csrf_and_are_scoped(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel, fake_google: FakeGoogle
) -> None:
    course, debt, testing = await course_with_topics(client, csrf)
    chunks = await add_material(
        course, MaterialKind.lecture, ("Technical debt is rework.", 1, vec(1.0))
    )
    await tag(debt, *chunks)
    r = await client.post(f"/api/topics/{testing}/notes:generate", json={}, headers=csrf)
    assert r.status_code == 409, r.text  # no material covers Testing
    r = await client.post(f"/api/topics/{debt}/notes:generate", json={})
    assert r.status_code == 403  # no CSRF token
    r = await client.post(f"/api/topics/{debt}/notes:generate", headers=csrf)
    assert r.status_code == 202, r.text  # the body is optional
    assert r.json()["detail"] == "short"
    model.outputs = [draft(("Short.", [1]))]
    await drain()
    path = f"/api/topics/{debt}/notes"
    async with new_client() as anonymous:
        assert (await anonymous.get(path)).status_code == 401
    async with new_client() as other:
        token = {"x-csrf-token": await sign_in_other(other, fake_google)}
        assert (await other.get(path)).status_code == 404
        r = await other.post(f"{path}:generate", json={}, headers=token)
        assert r.status_code == 404
        assert r.headers["content-type"] == "application/problem+json"


async def test_a_cited_pdf_page_is_rendered_the_first_time_it_is_opened(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course, _, _ = await course_with_topics(client, csrf)
    async with transaction() as db:
        user_id = await db.scalar(select(Course.user_id).where(Course.id == course))
        assert user_id is not None
        row = Material(
            user_id=user_id,
            course_id=course,
            kind=MaterialKind.lecture,
            title="Week 3",
            storage_key=f"u/{user_id}/material/deck.pdf",
            mime="application/pdf",
            size_bytes=1,
            page_count=2,
            status=MaterialStatus.indexed,
        )
        db.add(row)
    store = storage_base.get_storage()
    await store.put(row.storage_key, two_page_pdf(), "application/pdf")
    key = service.page_key(user_id, row.id, 2, "png")
    assert not await store.exists(key)

    r = await client.get(f"/api/materials/{row.id}/file", params={"page": 2})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG")
    assert await store.exists(key)  # stored, so the next view only reads it
    r = await client.get(f"/api/materials/{row.id}/file", params={"page": 3})
    assert r.status_code == 404
