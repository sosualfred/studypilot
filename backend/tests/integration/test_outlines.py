"""Outline upload, extraction and review payload (M-02 part 1), on a fake model."""

from collections.abc import Sequence
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
import pytest
from pydantic_ai import BinaryContent
from pydantic_ai.exceptions import UnexpectedModelBehavior

from studypilot.capture.ai_schemas import AcademicEventCandidate
from studypilot.core.refs import SourceRef
from studypilot.courses import consumers
from studypilot.courses.ai_schemas import OutlineExtraction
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
    assert r.json()["detail"] == "Upload the outline as a PDF. Save a Word file as PDF first."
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
