"""Material ingestion (M-05): parse, chunk, embed and index, or fail and retry. Offline:
Markdown and PPTX parse without Docling's models, and a fake embedder stands in for FastEmbed."""

from io import BytesIO
from pathlib import Path
from uuid import UUID

import httpx
import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
import pytest
from PIL import Image
from pptx import Presentation  # pyright: ignore[reportMissingTypeStubs]
from pptx.util import Inches  # pyright: ignore[reportMissingTypeStubs]
from pydantic_ai import BinaryContent
from sqlalchemy import func, select

from studypilot.ai.embeddings import DIMENSIONS
from studypilot.core.db import transaction
from studypilot.core.errors import BudgetExhausted
from studypilot.materials import consumers, ingest, parsing
from studypilot.materials.ai_schemas import PageTranscription
from studypilot.materials.ingest import Parsed
from studypilot.materials.models import Chunk
from studypilot.materials.parsing import ChunkDraft
from studypilot.storage import base as storage_base
from studypilot.storage.local import LocalStorage

from .events_harness import assert_emitted, drain
from .google_fake import FakeGoogle, sign_in

pytestmark = pytest.mark.usefixtures("dbos_worker")


def fake_embed(texts: list[str]) -> list[list[float]]:
    """One deterministic unit vector per text, by its length."""
    return [
        [0.0] * (len(t) % DIMENSIONS) + [1.0] + [0.0] * (DIMENSIONS - len(t) % DIMENSIONS - 1)
        for t in texts
    ]


@pytest.fixture(autouse=True)
async def offline(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    await drain()  # events earlier modules left in the outbox
    local = LocalStorage(tmp_path)
    monkeypatch.setattr(storage_base, "get_storage", lambda: local)
    monkeypatch.setattr(ingest, "embed_passages", fake_embed)
    monkeypatch.setattr(ingest, "count_tokens", lambda text: len(text.split()))
    # In-process, so the patches here reach parsing (test_material_parsing covers isolated).
    monkeypatch.setattr(ingest, "isolated", lambda fn, *args: fn(*args))


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


async def upload(
    client: httpx.AsyncClient, csrf: dict[str, str], name: str, data: bytes, kind: str
) -> dict[str, str]:
    course = (
        await client.post(
            "/api/courses", json={"code": "SOEN 6431", "term": "2026-fall"}, headers=csrf
        )
    ).json()["id"]
    r = await client.post(
        f"/api/courses/{course}/materials",
        files={"file": (name, data, "application/octet-stream")},
        data={"kind": kind},
        headers=csrf,
    )
    assert r.status_code == 202, r.text
    return r.json()


async def chunks_of(material_id: str) -> list[Chunk]:
    async with transaction() as db:
        return list(
            await db.scalars(
                select(Chunk).where(Chunk.material_id == UUID(material_id)).order_by(Chunk.ordinal)
            )
        )


NOTES = b"""# Week 2

Program slicing keeps the statements that affect a variable.

## Static slicing

A static slice holds for every input.

```python
def f(x):
    return x + 1
```
"""


async def test_markdown_notes_are_chunked_embedded_and_searchable(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    material = await upload(client, csrf, "week2.md", NOTES, "notes")
    await drain()
    got = (await client.get(f"/api/materials/{material['id']}")).json()
    assert (got["status"], got["error_code"]) == ("indexed", None)
    await assert_emitted("MaterialIndexed", material_id=material["id"], chunk_count=1)

    rows = await chunks_of(material["id"])  # both sections are small, so they share a chunk
    assert [(c.ordinal, c.heading_path, c.kind, c.parse_method) for c in rows] == [
        (0, ["Week 2"], "content", "docling"),
    ]
    assert "return x + 1" in rows[0].text  # the code block too
    assert rows[0].token_count == len(rows[0].text.split())
    assert len(rows[0].embedding) == DIMENSIONS
    async with transaction() as db:  # the generated tsvector serves full-text search
        hits = await db.scalar(
            select(func.count())
            .select_from(Chunk)
            .where(
                Chunk.material_id == UUID(material["id"]),
                Chunk.tsv.bool_op("@@")(func.plainto_tsquery("english", "inputs")),
            )
        )
    assert hits == 1


async def test_a_deck_yields_one_chunk_per_slide_and_assignments_keep_their_kind(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    deck = Presentation()
    for text in ("Technical debt is borrowed time.", "Pay it down with refactoring."):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.shapes.add_textbox(Inches(0), Inches(0), Inches(9), Inches(1)).text_frame.text = text
    out = BytesIO()
    deck.save(out)
    material = await upload(client, csrf, "debt.pptx", out.getvalue(), "assignment")
    await drain()
    rows = await chunks_of(material["id"])
    assert [(c.slide_no, c.page_no, c.kind) for c in rows] == [
        (1, None, "assignment"),
        (2, None, "assignment"),
    ]


async def test_a_failure_emits_material_failed_and_retry_indexes_it(
    client: httpx.AsyncClient, csrf: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(data: bytes, ext: str) -> object:
        raise RuntimeError("cannot parse")

    monkeypatch.setattr(ingest, "convert", broken)
    material = await upload(client, csrf, "week2.md", NOTES, "lecture")
    await drain()
    got = (await client.get(f"/api/materials/{material['id']}")).json()
    assert (got["status"], got["error_code"]) == ("failed", "parse_failed")
    await assert_emitted("MaterialFailed", material_id=material["id"], reason_code="parse_failed")
    assert await chunks_of(material["id"]) == []

    monkeypatch.setattr(ingest, "convert", parsing.convert)  # it parses again
    url = f"/api/materials/{material['id']}/retry"
    r = await client.post(url, headers=csrf)
    assert (r.status_code, r.json()["status"]) == (202, "uploaded")
    await drain()
    assert (await client.get(f"/api/materials/{material['id']}")).json()["status"] == "indexed"
    assert len(await chunks_of(material["id"])) == 1
    r = await client.post(url, headers=csrf)
    assert (r.status_code, r.json()["detail"]) == (409, "Only a failed material can be retried.")


async def test_an_error_after_parsing_leaves_the_material_retryable(
    client: httpx.AsyncClient, csrf: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # What a workflow replayed across a change to its steps saw: the old parse step's output.
    monkeypatch.setattr(ingest, "parse", lambda data, ext: DOCLING.drafts)
    material = await upload(client, csrf, "week2.md", NOTES, "notes")
    await drain()
    got = (await client.get(f"/api/materials/{material['id']}")).json()
    assert (got["status"], got["error_code"]) == ("failed", "error")
    await assert_emitted("MaterialFailed", material_id=material["id"], reason_code="error")


def two_page_pdf() -> bytes:
    document = pdfium.PdfDocument.new()
    for _ in range(2):
        document.new_page(612, 792)
    out = BytesIO()
    document.save(out)
    document.close()
    return out.getvalue()


DOCLING = Parsed(
    drafts=[
        ChunkDraft("Limits and slopes.", 3, 1, None, ["Week 2"], None),
        ChunkDraft("x2 dx", 2, 2, None, ["Week 2"], None),  # Docling's take on a formula
    ],
    transcribe=[2],
    slides=False,
)


class FakeTranscriber:
    def __init__(self, output: PageTranscription | Exception) -> None:
        self.output = output
        self.prompts: list[list[object]] = []

    async def __call__(self, agent: object, prompt: list[object], **_: object) -> PageTranscription:
        self.prompts.append(prompt)
        if isinstance(self.output, Exception):
            raise self.output
        return self.output


async def test_a_math_page_is_transcribed_and_its_image_is_served(
    client: httpx.AsyncClient, csrf: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingest, "parse", lambda data, ext: DOCLING)  # parsing PDFs needs models
    fake = FakeTranscriber(PageTranscription(markdown="$$\\int_0^1 x^2\\,dx = \\frac{1}{3}$$"))
    monkeypatch.setattr(consumers, "run_structured", fake)
    material = await upload(client, csrf, "week2.pdf", two_page_pdf(), "lecture")
    await drain()

    rows = await chunks_of(material["id"])
    assert [(c.page_no, c.parse_method, c.text) for c in rows] == [
        (1, "docling", "Limits and slopes."),
        (2, "vision", "$$\\int_0^1 x^2\\,dx = \\frac{1}{3}$$"),
    ]
    assert rows[1].heading_path == ["Week 2"]
    [prompt] = fake.prompts
    assert isinstance(prompt[1], BinaryContent)  # the rendered page
    assert prompt[1].media_type == "image/png"
    r = await client.get(f"/api/materials/{material['id']}/file", params={"page": 2})
    assert (r.status_code, r.headers["content-type"]) == (200, "image/png")


async def test_a_page_the_model_cannot_read_keeps_doclings_text(
    client: httpx.AsyncClient, csrf: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingest, "parse", lambda data, ext: DOCLING)
    monkeypatch.setattr(consumers, "run_structured", FakeTranscriber(BudgetExhausted("ingest")))
    material = await upload(client, csrf, "week2.pdf", two_page_pdf(), "lecture")
    await drain()
    assert (await client.get(f"/api/materials/{material['id']}")).json()["status"] == "indexed"
    rows = await chunks_of(material["id"])
    assert [(c.page_no, c.parse_method) for c in rows] == [(1, "docling"), (2, "docling")]


def photo_with_gps() -> bytes:
    exif = Image.Exif()
    exif[0x8825] = {2: (45.0, 30.0, 0.0)}  # GPSInfo: a latitude
    out = BytesIO()
    Image.new("RGB", (40, 30), "white").save(out, "JPEG", exif=exif)
    return out.getvalue()


async def test_a_photo_is_one_page_read_by_the_transcriber(
    client: httpx.AsyncClient, csrf: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeTranscriber(PageTranscription(markdown="Midterm: chapters 1 to 4."))
    monkeypatch.setattr(consumers, "run_structured", fake)
    material = await upload(client, csrf, "board.heic.jpeg", photo_with_gps(), "notes")
    assert (material["mime"], material["page_count"]) == ("image/jpeg", None)
    await drain()

    rows = await chunks_of(material["id"])
    assert [(c.page_no, c.parse_method, c.text) for c in rows] == [
        (1, "vision", "Midterm: chapters 1 to 4."),
    ]
    [prompt] = fake.prompts
    assert isinstance(prompt[1], BinaryContent)
    assert prompt[1].media_type == "image/jpeg"
    stored = await client.get(f"/api/materials/{material['id']}/file")
    assert stored.headers["content-type"] == "image/jpeg"
    with Image.open(BytesIO(stored.content)) as image:
        assert not image.getexif()  # no GPS or other EXIF data kept


async def test_a_web_page_is_indexed_and_served_without_its_scripts_or_images(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    page = b"<title>Schedule</title><h1>Week 3</h1><p>Design patterns.</p><script>x()</script>"
    material = await upload(client, csrf, "Schedule.html", page, "reading")
    await drain()
    rows = await chunks_of(material["id"])
    assert [(c.heading_path, c.parse_method) for c in rows] == [(["Week 3"], "docling")]
    assert "Design patterns." in rows[0].text
    served = await client.get(f"/api/materials/{material['id']}/file")
    assert served.headers["content-type"] == "text/html; charset=utf-8"
    assert served.headers["content-security-policy"].startswith("sandbox; default-src 'none'")
