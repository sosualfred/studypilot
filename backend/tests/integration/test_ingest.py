"""Material ingestion (M-05): parse, chunk, embed and index, or fail and retry. Offline:
Markdown and PPTX parse without Docling's models, and a fake embedder stands in for FastEmbed."""

from io import BytesIO
from pathlib import Path
from uuid import UUID

import httpx
import pytest
from pptx import Presentation  # pyright: ignore[reportMissingTypeStubs]
from pptx.util import Inches  # pyright: ignore[reportMissingTypeStubs]
from sqlalchemy import func, select

import studypilot.materials.consumers  # noqa: F401  # pyright: ignore[reportUnusedImport]
from studypilot.ai.embeddings import DIMENSIONS
from studypilot.core.db import transaction
from studypilot.materials import ingest, parsing
from studypilot.materials.models import Chunk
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
    await assert_emitted("MaterialIndexed", material_id=material["id"], chunk_count=2)

    rows = await chunks_of(material["id"])
    assert [(c.ordinal, c.heading_path, c.kind, c.parse_method) for c in rows] == [
        (0, ["Week 2"], "content", "docling"),
        (1, ["Week 2", "Static slicing"], "content", "docling"),
    ]
    assert "return x + 1" in rows[1].text  # the code block stays in its section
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
    assert len(await chunks_of(material["id"])) == 2
    r = await client.post(url, headers=csrf)
    assert (r.status_code, r.json()["detail"]) == (409, "Only a failed material can be retried.")
