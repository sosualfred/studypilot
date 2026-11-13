"""Deadlines from course materials (M-21): an indexed material's dated passages become one capture
for its course, read like any other. Offline: Markdown parses without Docling's models, a fake
embedder stands in for FastEmbed, and the model is faked at run_structured."""

from pathlib import Path
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select

from studypilot.capture import consumers
from studypilot.capture.ai_schemas import DeadlineExtraction
from studypilot.capture.models import Capture
from studypilot.core.db import transaction
from studypilot.events import emit, new_event
from studypilot.materials import ingest
from studypilot.materials.events import MaterialIndexed
from studypilot.storage import base as storage_base
from studypilot.storage.local import LocalStorage

from .events_harness import drain
from .google_fake import FakeGoogle, sign_in
from .test_extraction import FakeModel, found
from .test_ingest import fake_embed

pytestmark = pytest.mark.usefixtures("dbos_worker")

ASSIGNMENT = b"""# Assignment 3

Refactor the parser and add tests.

## Submission

Assignment 3 is due Nov 17 at 11:55 pm on Moodle.
"""


@pytest.fixture
async def model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeModel:
    await drain()  # events earlier modules left in the outbox
    store = LocalStorage(tmp_path)
    monkeypatch.setattr(storage_base, "get_storage", lambda: store)
    monkeypatch.setattr(ingest, "embed_passages", fake_embed)
    monkeypatch.setattr(ingest, "count_tokens", lambda text: len(text.split()))
    monkeypatch.setattr(ingest, "isolated", lambda fn, *args: fn(*args))
    fake = FakeModel()
    monkeypatch.setattr(consumers, "run_structured", fake)
    return fake


@pytest.fixture
async def course(client: httpx.AsyncClient, fake_google: FakeGoogle) -> tuple[str, dict[str, str]]:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    r = await client.post(
        "/api/courses", json={"code": "SOEN 6431", "term": "2026-fall"}, headers=csrf
    )
    return r.json()["id"], csrf


async def upload(
    client: httpx.AsyncClient, course: tuple[str, dict[str, str]], data: bytes, kind: str
) -> str:
    course_id, csrf = course
    r = await client.post(
        f"/api/courses/{course_id}/materials",
        files={"file": ("doc.md", data, "application/octet-stream")},
        data={"kind": kind},
        headers=csrf,
    )
    assert r.status_code == 202, r.text
    await drain()
    return r.json()["id"]


async def captures_of(material_id: str) -> list[Capture]:
    async with transaction() as db:
        query = select(Capture).where(Capture.idempotency_key == f"material:{material_id}")
        return list(await db.scalars(query))


async def test_a_dated_material_yields_candidates_for_its_course(
    client: httpx.AsyncClient, course: tuple[str, dict[str, str]], model: FakeModel
) -> None:
    model.outputs.append(
        DeadlineExtraction(
            candidates=[
                found(type="assignment", title="Assignment 3", due_local="2026-11-17T23:55")
            ]
        )
    )
    material = await upload(client, course, ASSIGNMENT, "assignment")
    [capture] = await captures_of(material)
    assert (capture.course_id, capture.material_id) == (UUID(course[0]), UUID(material))
    assert capture.text_content is not None
    assert "due Nov 17 at 11:55 pm" in capture.text_content
    detail = (await client.get(f"/api/captures/{capture.id}")).json()
    assert detail["material_id"] == material
    assert [(c["title"], c["course_id"]) for c in detail["candidates"]] == [
        ("Assignment 3", course[0])
    ]

    # Indexed again (a retry, a replay): still one capture, and one model call.
    async with transaction() as db:
        payload = MaterialIndexed(
            material_id=UUID(material), course_id=UUID(course[0]), chunk_count=1
        )
        await emit(db, new_event(payload, aggregate_id=UUID(material), user_id=capture.user_id))
    await drain()
    assert len(await captures_of(material)) == 1
    assert len(model.prompts) == 1


async def test_no_dates_or_an_old_exam_spend_no_model_call(
    client: httpx.AsyncClient, course: tuple[str, dict[str, str]], model: FakeModel
) -> None:
    notes = await upload(client, course, b"# Week 3\n\nTechnical debt has interest.\n", "lecture")
    exam = await upload(client, course, b"# Final exam\n\nHeld on Dec 12, 2019.\n", "past_exam")
    assert await captures_of(notes) == []
    assert await captures_of(exam) == []
    assert model.prompts == []
