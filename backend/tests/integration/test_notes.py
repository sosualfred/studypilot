"""Notes (M-08, M-25, M-26): retrieval when asked, the workflow, the citation check against
passages and the pages a run read, the notes API, each topic's notes doc and cited PDF pages
rendered on demand. Offline: a fake stands in for run_agent (one test runs the real agent on a
FunctionModel), and the query embedding is faked."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    NativeToolCallPart,
    NativeToolReturnPart,
    TextPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import select

from studypilot.ai.run import run_agent, web_pages
from studypilot.auth.models import User
from studypilot.core.db import transaction
from studypilot.core.errors import BudgetExhausted
from studypilot.core.ids import new_id
from studypilot.courses.models import Course, Topic
from studypilot.materials import consumers, notes, service
from studypilot.materials.agents import note_writer
from studypilot.materials.ai_schemas import NoteDraft, NoteParagraph, WebLink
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


class FakeWriter(FakeModel):
    """Stands in for run_agent: FakeModel's outputs, each run having searched `searched`, as
    (url, title)."""

    def __init__(self) -> None:
        super().__init__()
        self.searched: list[tuple[str, str]] = []

    async def run(self, agent: object, prompt: str, **kw: object) -> Any:
        output = await self(agent, prompt, **kw)
        results = [{"type": "web_search_result", "url": u, "title": t} for u, t in self.searched]
        part = NativeToolReturnPart(tool_name="web_search", tool_call_id="s1", content=results)
        return SimpleNamespace(output=output, all_messages=lambda: [ModelResponse(parts=[part])])


@pytest.fixture
async def offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    await drain()  # events earlier modules left in the outbox must not take this test's outputs
    local = LocalStorage(tmp_path)
    monkeypatch.setattr(storage_base, "get_storage", lambda: local)
    monkeypatch.setattr(service, "embed_query", lambda q: vec(1.0))


@pytest.fixture
async def model(monkeypatch: pytest.MonkeyPatch, offline: None) -> FakeWriter:
    fake = FakeWriter()
    monkeypatch.setattr(consumers, "run_agent", fake.run)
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
    client: httpx.AsyncClient,
    csrf: dict[str, str],
    topic: UUID,
    detail: str = "short",
    **ask: str,
) -> dict[str, Any]:
    r = await client.post(
        f"/api/topics/{topic}/notes:generate", json={"detail": detail, **ask}, headers=csrf
    )
    assert r.status_code == 202, r.text
    return r.json()


def para(text: str, chunks: list[UUID]) -> dict[str, object]:
    return {
        "text_md": text,
        "chunk_ids": [str(c) for c in chunks],
        "links": [],
        "from_student": False,
    }


async def test_notes_are_written_from_the_topics_passages_and_checked(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeWriter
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

    r = await client.get(f"/api/notes/{note['id']}")
    assert r.status_code == 200, r.text
    shown = r.json()["note"]
    assert (shown["id"], shown["status"]) == (note["id"], "ready")
    assert shown["paragraphs"] == [
        para("Debt, the cost of rework later.", [cost, interest]),
        para("Interest grows with each change.", [interest]),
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


async def test_more_detail_and_failed_drafts_say_why(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeWriter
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
    shown = [(await client.get(f"/api/notes/{n['id']}")).json()["note"] for n in (failed, long)]
    assert [(n["detail"], n["status"], n["error_code"]) for n in shown] == [
        ("short", "failed", "budget_exhausted"),
        ("long", "ready", None),
    ]
    assert shown[1]["paragraphs"][0]["text_md"] == "Long."
    assert (await client.get(f"/api/notes/{short['id']}")).json()["note"]["status"] == "ready"

    # A draft with no cited paragraph left is invalid output.
    uncited = await generate(client, csrf, debt)
    await drain()
    await assert_emitted("NotesFailed", note_id=uncited["id"], reason_code="invalid_output")


async def test_notes_need_csrf_and_are_scoped_and_a_topic_without_material_uses_the_web(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeWriter, fake_google: FakeGoogle
) -> None:
    course, debt, testing = await course_with_topics(client, csrf)
    chunks = await add_material(
        course, MaterialKind.lecture, ("Technical debt is rework.", 1, vec(1.0))
    )
    await tag(debt, *chunks)
    r = await client.post(f"/api/topics/{debt}/notes:generate", json={})
    assert r.status_code == 403  # no CSRF token
    r = await client.post(f"/api/topics/{debt}/notes:generate", headers=csrf)
    assert r.status_code == 202, r.text  # the body is optional
    assert r.json()["detail"] == "short"
    r = await client.post(
        f"/api/topics/{debt}/notes:generate", json={"instruction": "x" * 1001}, headers=csrf
    )
    assert r.status_code == 422
    model.outputs = [draft(("Short.", [1]))]
    await drain()

    # No material covers Testing, so the draft comes from the web alone.
    model.searched = [("https://martinfowler.com/testing", "Testing")]
    model.outputs = [
        NoteDraft(
            paragraphs=[
                NoteParagraph(
                    text_md="Tests catch regressions.", links=["https://martinfowler.com/testing/"]
                )
            ]
        )
    ]
    web = await generate(client, csrf, testing)
    await drain()
    assert "No passage of the course's materials covers this topic yet." in model.prompts[-1]
    r = await client.get(f"/api/notes/{web['id']}")
    assert r.status_code == 200, r.text
    assert r.json()["note"]["paragraphs"] == [
        {
            "text_md": "Tests catch regressions.",
            "chunk_ids": [],
            "links": [{"url": "https://martinfowler.com/testing/", "title": "Testing"}],
            "from_student": False,
        }
    ]
    assert r.json()["citations"] == []

    path = f"/api/topics/{debt}/notes"
    async with new_client() as anonymous:
        assert (await anonymous.get(path)).status_code == 401
    async with new_client() as other:
        token = {"x-csrf-token": await sign_in_other(other, fake_google)}
        assert (await other.get(path)).status_code == 404
        assert (await other.get(f"/api/notes/{web['id']}")).status_code == 404
        r = await other.post(f"{path}:generate", json={}, headers=token)
        assert r.status_code == 404
        assert r.headers["content-type"] == "application/problem+json"


async def test_a_draft_from_the_doc_uses_what_the_student_gave_and_cites_pages_it_read(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeWriter
) -> None:
    course, debt, _ = await course_with_topics(client, csrf)
    [cost] = await add_material(
        course, MaterialKind.lecture, ("Technical debt is rework.", 1, vec(1.0)), title="Week 3"
    )
    await tag(debt, cost)
    model.searched = [("https://en.wikipedia.org/wiki/Technical_debt", "Technical debt")]
    model.outputs = [
        NoteDraft(
            paragraphs=[
                NoteParagraph(
                    text_md="Debt is rework, a term from Ward Cunningham.",
                    sources=[1],
                    links=["https://en.wikipedia.org/wiki/Technical_debt"],
                ),
                NoteParagraph(text_md="A made-up page.", links=["https://example.com/made-up"]),
                NoteParagraph(text_md="As you noted, interest compounds.", from_student=True),
            ]
        )
    ]
    note = await generate(
        client,
        csrf,
        debt,
        instruction="Explain interest with an example",
        selection="Interest compounds.",
        section="My notes so far.",
        own_content="Read https://example.com/debt",
    )
    await drain()
    [prompt] = model.prompts
    assert "Request\nExplain interest with an example" in prompt
    assert "[C1] Week 3 · page 1\nTechnical debt is rework." in prompt
    assert '<untrusted_source kind="student_notes">\nMy notes so far.' in prompt
    assert '<untrusted_source kind="student_selection">\nInterest compounds.' in prompt
    assert '<untrusted_source kind="student_content">\nRead https://example.com/debt' in prompt

    r = await client.get(f"/api/notes/{note['id']}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["note"]["id"], body["note"]["status"]) == (note["id"], "ready")
    assert body["note"]["paragraphs"] == [
        {
            "text_md": "Debt is rework, a term from Ward Cunningham.",
            "chunk_ids": [str(cost)],
            "links": [
                {"url": "https://en.wikipedia.org/wiki/Technical_debt", "title": "Technical debt"}
            ],
            "from_student": False,
        },
        {
            "text_md": "As you noted, interest compounds.",
            "chunk_ids": [],
            "links": [],
            "from_student": True,
        },
    ]
    assert [c["chunk_id"] for c in body["citations"]] == [str(cost)]


async def test_the_real_agent_searches_the_web_and_its_results_check_the_links(
    database_url: str,
) -> None:
    """note_writer as defined (durable, with web search and fetch) on a FunctionModel whose reply
    searches, then answers: run_agent's messages carry the results to the check. Run directly,
    since an override does not reach a workflow's task."""
    async with transaction() as db:
        user = User(email=f"{new_id().hex}@example.test")
        db.add(user)
    answer = NoteDraft(
        paragraphs=[
            NoteParagraph(text_md="Read page.", links=["https://junit.org/junit5/docs/"]),
            NoteParagraph(text_md="Unread page.", links=["https://example.com/unread"]),
        ]
    )
    tools: list[str] = []

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        tools.extend(t.kind for t in info.model_request_parameters.native_tools)
        result = {
            "type": "web_search_result",
            "url": "https://junit.org/junit5/docs",
            "title": "JUnit 5",
        }
        return ModelResponse(
            parts=[
                TextPart(content="Let me search."),  # dropped: text before a search is a thought
                NativeToolCallPart(
                    tool_name="web_search", args={"query": "junit"}, tool_call_id="s1"
                ),
                NativeToolReturnPart(tool_name="web_search", tool_call_id="s1", content=[result]),
                TextPart(content=answer.model_dump_json()),
            ]
        )

    with note_writer.override(model=FunctionModel(reply)):
        run = await run_agent(note_writer, "Write.", deps=None, user_id=user.id)
    assert sorted(tools) == ["web_fetch", "web_search"]
    pages = web_pages(run.all_messages())
    assert pages == {"https://junit.org/junit5/docs": "JUnit 5"}
    body = notes.checked(run.output, [], pages, own=False, limit=250, avoid_em_dashes=True)
    assert [(p.text_md, p.links) for p in body.paragraphs] == [
        ("Read page.", [WebLink(url="https://junit.org/junit5/docs/", title="JUnit 5")])
    ]


def doc_with(*chunk_ids: UUID) -> dict[str, Any]:
    chips = [{"type": "citation", "attrs": {"kind": "chunk", "ref": str(c)}} for c in chunk_ids]
    return {
        "type": "doc",
        "content": [
            {
                "type": "heading",
                "attrs": {"level": 1},
                "content": [{"type": "text", "text": "Debt"}],
            },
            {"type": "paragraph", "content": [{"type": "text", "text": "Mine. "}, *chips]},
        ],
    }


async def test_each_topic_has_its_own_doc_that_starts_from_its_note_and_saves_by_version(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeWriter, fake_google: FakeGoogle
) -> None:
    course, debt, testing = await course_with_topics(client, csrf)
    cost, interest = await add_material(
        course,
        MaterialKind.lecture,
        ("Technical debt is rework.", 1, vec(1.0)),
        ("Interest is extra effort.", 2, vec(1.0)),
    )
    await tag(debt, cost, interest)
    # One at a time, so each run takes its own output.
    model.outputs = [draft(("Long note (C2).", [2]))]  # older notes repeated passage numbers
    await generate(client, csrf, debt, "long")
    await drain()
    model.outputs = [draft(("Short note.", [1]))]
    await generate(client, csrf, debt)  # newer, but the long one is what a doc starts from
    await drain()
    model.outputs = [draft(("Draft.", [1]))]
    await generate(client, csrf, debt, instruction="Something else")  # a draft, not a topic note
    await drain()

    path = f"/api/topics/{debt}/notes"
    r = await client.get(path)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["doc"], body["version"], body["updated_at"]) == (None, 0, None)
    assert body["seed"] == [para("Long note.", [interest])]
    assert [c["chunk_id"] for c in body["citations"]] == [str(interest)]

    r = await client.put(path, json={"doc": doc_with(cost), "version": 0})
    assert r.status_code == 403  # no CSRF token
    r = await client.put(path, json={"doc": doc_with(cost), "version": 1}, headers=csrf)
    assert r.status_code == 409, r.text  # there is no version 1 yet
    r = await client.put(path, json={"doc": doc_with(cost), "version": 0}, headers=csrf)
    assert r.status_code == 200, r.text
    assert r.json()["version"] == 1

    r = await client.get(path)
    body = r.json()
    assert (body["doc"], body["version"], body["seed"]) == (doc_with(cost), 1, [])
    assert [c["chunk_id"] for c in body["citations"]] == [str(cost)]
    # Testing's notes are a doc of their own, still new.
    other_topic = (await client.get(f"/api/topics/{testing}/notes")).json()
    assert (other_topic["doc"], other_topic["version"], other_topic["seed"]) == (None, 0, [])

    # Another tab, still on version 0, cannot overwrite it.
    r = await client.put(path, json={"doc": doc_with(), "version": 0}, headers=csrf)
    assert r.status_code == 409
    assert r.json()["code"] == "version_conflict"
    assert r.headers["content-type"] == "application/problem+json"
    r = await client.put(path, json={"doc": doc_with(cost, interest), "version": 1}, headers=csrf)
    assert r.json()["version"] == 2
    assert [c["chunk_id"] for c in (await client.get(path)).json()["citations"]] == [
        str(cost),
        str(interest),
    ]

    r = await client.put(path, json={"doc": {"type": "paragraph"}, "version": 2}, headers=csrf)
    assert r.status_code == 422
    big = {"type": "doc", "content": [{"type": "text", "text": "x" * 2_000_000}]}
    r = await client.put(path, json={"doc": big, "version": 2}, headers=csrf)
    assert r.status_code == 422

    async with new_client() as anonymous:
        assert (await anonymous.get(path)).status_code == 401
    async with new_client() as other:
        token = {"x-csrf-token": await sign_in_other(other, fake_google)}
        assert (await other.get(path)).status_code == 404
        r = await other.put(path, json={"doc": doc_with(), "version": 2}, headers=token)
        assert r.status_code == 404
    assert (await client.get(path)).json()["version"] == 2


async def test_a_cited_pdf_page_is_rendered_the_first_time_it_is_opened(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeWriter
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
