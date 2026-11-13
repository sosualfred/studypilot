"""Outline upload, extraction and review payload (M-02 part 1), on a fake model."""

from collections.abc import Sequence
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
import pytest
from docx import Document  # pyright: ignore[reportMissingTypeStubs]
from pydantic_ai import BinaryContent
from pydantic_ai.exceptions import UnexpectedModelBehavior
from sqlalchemy import func, select

from studypilot.capture.ai_schemas import AcademicEventCandidate
from studypilot.core.db import transaction
from studypilot.core.refs import SourceRef
from studypilot.courses import consumers
from studypilot.courses.ai_schemas import OutlineExtraction
from studypilot.courses.models import LearningObjective, Topic
from studypilot.courses.schemas import AiPolicy, ComponentDraft, ComponentKind, TopicDraft
from studypilot.storage import base as storage_base
from studypilot.storage.local import LocalStorage

from .events_harness import assert_emitted, drain
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other

pytestmark = pytest.mark.usefixtures("dbos_worker")


class FakeModel:
    """Stands in for run_structured: returns (or raises) the queued outputs, records prompts."""

    def __init__(self) -> None:
        self.outputs: list[OutlineExtraction | Exception] = []
        self.prompts: list[list[Any]] = []

    async def __call__(
        self, agent: object, prompt: Sequence[Any], **_: object
    ) -> OutlineExtraction:
        self.prompts.append(list(prompt))
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return output


@pytest.fixture
async def model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> FakeModel:
    await drain()  # events earlier modules left in the outbox must not take this test's outputs
    store = LocalStorage(tmp_path)
    monkeypatch.setattr(storage_base, "get_storage", lambda: store)
    fake = FakeModel()
    monkeypatch.setattr(consumers, "run_structured", fake)
    return fake


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


def pdf(pages: int) -> bytes:
    document = pdfium.PdfDocument.new()
    for _ in range(pages):
        document.new_page(612, 792)
    out = BytesIO()
    document.save(out)
    document.close()
    return out.getvalue()


def quoted(quote: str) -> SourceRef:
    return SourceRef(kind="pdf", page=1, quote=quote)


SCHEME = [
    ComponentDraft(
        name="Assignments",
        kind=ComponentKind.assignment,
        weight_pct=Decimal(20),
        item_count=4,
        source=quoted("Assignments (4) 20%"),
    ),
    ComponentDraft(
        name="Midterm",
        kind=ComponentKind.midterm,
        weight_pct=Decimal(30),
        source=quoted("Midterm 30%"),
    ),
    ComponentDraft(
        name="Final exam", kind=ComponentKind.final, weight_pct=Decimal(45), source=quoted("")
    ),
]


async def new_course(client: httpx.AsyncClient, csrf: dict[str, str]) -> str:
    body = {"code": "SOEN 6431", "term": "2026-fall", "title": "Software maintenance"}
    return (await client.post("/api/courses", json=body, headers=csrf)).json()["id"]


async def upload(
    client: httpx.AsyncClient, csrf: dict[str, str], course: str, data: bytes, name: str
) -> httpx.Response:
    files = {"file": (name, data, "application/octet-stream")}
    return await client.post(f"/api/courses/{course}/outline", files=files, headers=csrf)


async def test_an_outline_is_extracted_checked_and_converted_for_review(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course = await new_course(client, csrf)
    model.outputs.append(
        OutlineExtraction(
            course_code="SOEN 6431",
            components=SCHEME,
            events=[
                AcademicEventCandidate.model_validate(
                    {
                        "type": "midterm",
                        "title": "Midterm",
                        "start_local": "2026-10-15T18:00",
                        "end_local": "2026-10-15T20:00",
                        "source": quoted("Midterm October 15, 6 to 8 pm"),
                    }
                ),
                AcademicEventCandidate.model_validate(
                    {"type": "quiz", "title": "Quiz", "source": quoted("Week 3 quiz")}
                ),
            ],
            topics=[TopicDraft(name="Program slicing", week=2, objectives=["Slice a program"])],
            ai_policy_level=AiPolicy.limited,
            ai_policy_text="GenAI levels are assigned to each assessment.",
        )
    )
    r = await upload(client, csrf, course, pdf(2), "outline.pdf")
    assert r.status_code == 202, r.text
    outline = r.json()
    assert (outline["status"], outline["page_count"], outline["review"]) == ("received", 2, None)

    await drain()
    await assert_emitted("OutlineExtracted", extraction_id=outline["id"], components=3)
    review = (await client.get(f"/api/outline-extractions/{outline['id']}")).json()
    assert review["status"] == "extracted"
    body = review["review"]
    assert [c["name"] for c in body["components"]] == ["Assignments", "Midterm", "Final exam"]
    assert body["warnings"] == [
        "Weights add up to 95%, not 100%.",
        "No source quote for Final exam.",
    ]
    # The model's wall time, converted by code; the undated quiz is left out.
    assert [(e["title"], e["start_at"]) for e in body["events"]] == [
        ("Midterm", "2026-10-15T22:00:00Z")
    ]
    assert body["topics"][0]["objectives"] == ["Slice a program"]
    assert body["ai_policy_level"] == "limited"

    prompt = model.prompts[0]
    assert "SOEN 6431" in prompt[0]  # the course is in the context
    assert sum(isinstance(p, BinaryContent) for p in prompt) == 2  # one image per page


def word_outline() -> bytes:
    document = Document()
    document.add_heading("SOEN 6431 Software maintenance", 1)
    table = document.add_table(rows=3, cols=2)
    for row, cells in zip(
        table.rows,
        [("Component", "Weight"), ("Assignments", "40%"), ("Final exam", "60%")],
        strict=True,
    ):
        row.cells[0].text, row.cells[1].text = cells
    out = BytesIO()
    document.save(out)
    return out.getvalue()


async def test_a_word_outline_goes_to_the_model_as_markdown_text(
    client: httpx.AsyncClient,
    csrf: dict[str, str],
    model: FakeModel,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(consumers, "isolated", lambda fn, *args: fn(*args))  # in-process
    course = await new_course(client, csrf)
    model.outputs.append(OutlineExtraction(components=SCHEME))
    r = await upload(client, csrf, course, word_outline(), "Outline.docx")
    assert r.status_code == 202, r.text
    assert r.json()["page_count"] == 1
    await drain()
    await assert_emitted("OutlineExtracted", extraction_id=r.json()["id"], components=3)

    [prompt] = model.prompts
    assert prompt[1] == "Page 1"
    assert not any(isinstance(p, BinaryContent) for p in prompt)  # no page image
    assert '<untrusted_source kind="docx_text" page="1">' in prompt[2]
    assert "| Assignments | 40% |" in prompt[2]  # the table, as compact Markdown

    macros = word_outline()  # a .docx name does not let a macro package through
    r = await upload(client, csrf, course, macros, "Outline.docm")
    assert r.status_code == 415


async def test_a_model_failure_marks_the_outline_failed(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course = await new_course(client, csrf)
    model.outputs.append(UnexpectedModelBehavior("bad output"))
    outline = (await upload(client, csrf, course, pdf(1), "outline.pdf")).json()
    await drain()
    got = (await client.get(f"/api/outline-extractions/{outline['id']}")).json()
    assert (got["status"], got["error"]) == ("failed", "invalid_output")
    await assert_emitted("OutlineFailed", extraction_id=outline["id"], reason="invalid_output")


async def test_uploads_are_pdfs_within_limits_and_scoped_to_their_user(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle, model: FakeModel
) -> None:
    course = await new_course(client, csrf)
    r = await upload(client, csrf, course, b"\x89PNG\r\n\x1a\n" + bytes(64), "outline.png")
    assert r.status_code == 415
    assert r.json()["detail"] == "Upload the outline as a PDF or a Word file (.docx)."
    r = await upload(client, csrf, course, pdf(21), "outline.pdf")
    assert (r.status_code, r.json()["detail"]) == (413, "Outlines can have up to 20 pages.")
    r = await client.post(f"/api/courses/{course}/outline", headers=csrf)
    assert r.status_code == 422

    model.outputs.append(OutlineExtraction(components=SCHEME))
    outline = (await upload(client, csrf, course, pdf(1), "outline.pdf")).json()
    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        assert (await upload(other, other_csrf, course, pdf(1), "x.pdf")).status_code == 404
        assert (await other.get(f"/api/outline-extractions/{outline['id']}")).status_code == 404
    r = await client.post(
        f"/api/courses/{course}/outline", files={"file": ("x.pdf", pdf(1))}
    )  # no CSRF token
    assert r.status_code == 403
    await drain()


CONFIRM: dict[str, Any] = {
    "components": [
        {"name": "Assignments", "kind": "assignment", "weight_pct": "20", "item_count": 4},
        {"name": "Midterm", "kind": "midterm", "weight_pct": "30"},
        {"name": "Final exam", "kind": "final", "weight_pct": "50"},
    ],
    "events": [
        {
            "type": "midterm",
            "title": "Midterm",
            "start_at": "2026-10-15T22:00:00Z",
            "end_at": "2026-10-16T00:00:00Z",
            "timezone": "America/Toronto",
        }
    ],
    "topics": [
        {"name": "Program slicing", "week": 2, "objectives": ["Slice a program"]},
        {"name": "program SLICING"},  # the same topic, differently cased
    ],
    "ai_policy": "limited",
    "ai_policy_text": "GenAI levels are assigned per assessment.",
    "letter_cutoffs": None,
    "allowed_aids": None,
}


async def extracted(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> tuple[str, str]:
    course = await new_course(client, csrf)
    model.outputs.append(OutlineExtraction(components=SCHEME))
    outline = (await upload(client, csrf, course, pdf(1), "outline.pdf")).json()
    await drain()
    return course, outline["id"]


async def test_nothing_is_saved_before_confirm_and_confirm_writes_it_all(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course, outline = await extracted(client, csrf, model)
    url = f"/api/outline-extractions/{outline}/confirm"
    assert (await client.get(f"/api/courses/{course}/grading-scheme")).json()["components"] == []
    async with transaction() as db:
        assert await db.scalar(select(func.count()).where(Topic.course_id == UUID(course))) == 0

    short = {**CONFIRM, "components": CONFIRM["components"][:2]}
    r = await client.post(url, json=short, headers=csrf)
    assert (r.status_code, r.json()["errors"][0]["field"]) == (422, "components")
    undated = {**CONFIRM, "events": [{"type": "quiz", "title": "Quiz"}]}
    r = await client.post(url, json=undated, headers=csrf)
    assert r.json()["errors"][0]["field"] == "events.0.due_at"

    r = await client.post(url, json=CONFIRM, headers=csrf)
    assert (r.status_code, r.json()["status"]) == (200, "confirmed"), r.text
    scheme = (await client.get(f"/api/courses/{course}/grading-scheme")).json()["components"]
    assert [(c["name"], c["weight_pct"]) for c in scheme] == [
        ("Assignments", "20.00"),
        ("Midterm", "30.00"),
        ("Final exam", "50.00"),
    ]
    assert (await client.get("/api/courses")).json()[0]["ai_policy"] == "limited"
    await assert_emitted("GradingSchemeSet", course_id=course)
    await assert_emitted("TopicsUpdated", course_id=course, added=["Program slicing"])
    await assert_emitted("CourseUpdated", course_id=course, changed_fields=["ai_policy"])
    confirmed = await assert_emitted("OutlineConfirmed", extraction_id=outline)

    await drain()  # the capture module creates the dated events, confirmed
    deadline = await assert_emitted("DeadlineConfirmed", title="Midterm", course_id=course)
    assert deadline.causation_id == confirmed.event_id
    async with transaction() as db:
        topics = list(await db.scalars(select(Topic).where(Topic.course_id == UUID(course))))
        assert [t.name for t in topics] == ["Program slicing"]
        objectives = await db.scalars(
            select(LearningObjective.text).where(LearningObjective.topic_id == topics[0].id)
        )
        assert list(objectives) == ["Slice a program"]

    r = await client.post(url, json=CONFIRM, headers=csrf)
    assert (r.status_code, r.json()["detail"]) == (409, "This outline is already confirmed.")


async def test_a_second_outline_without_cutoffs_keeps_the_courses(
    client: httpx.AsyncClient, csrf: dict[str, str], model: FakeModel
) -> None:
    course, first = await extracted(client, csrf, model)
    cutoffs = [{"letter": "A", "min_pct": "85"}, {"letter": "B", "min_pct": "70"}]
    body = {**CONFIRM, "letter_cutoffs": cutoffs, "allowed_aids": "One sheet"}
    r = await client.post(f"/api/outline-extractions/{first}/confirm", json=body, headers=csrf)
    assert r.status_code == 200, r.text

    model.outputs.append(OutlineExtraction(components=SCHEME))
    second = (await upload(client, csrf, course, pdf(1), "v2.pdf")).json()["id"]
    await drain()
    r = await client.post(f"/api/outline-extractions/{second}/confirm", json=CONFIRM, headers=csrf)
    assert r.status_code == 200, r.text
    projection = (await client.get(f"/api/courses/{course}/projection")).json()
    assert [c["letter"] for c in projection["cutoffs"]] == ["A", "B"]
    assert projection["cutoffs_assumed"] is False


async def test_confirm_is_scoped_and_needs_the_csrf_token(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle, model: FakeModel
) -> None:
    _, outline = await extracted(client, csrf, model)
    url = f"/api/outline-extractions/{outline}/confirm"
    assert (await client.post(url, json=CONFIRM)).status_code == 403
    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        assert (await other.post(url, json=CONFIRM, headers=other_csrf)).status_code == 404
