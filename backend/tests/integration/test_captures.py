"""Capture uploads, upload safety, idempotency and file streaming (P0-10)."""

from collections.abc import AsyncIterator
from io import BytesIO
from pathlib import Path

import httpx
import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
import pytest
from PIL import ExifTags, Image
from sqlalchemy import func, select

from studypilot.core import ratelimit
from studypilot.core.db import transaction
from studypilot.events.models import EventRow
from studypilot.storage import base as storage_base
from studypilot.storage.local import LocalStorage

from .events_harness import assert_emitted
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other

MB = 1024 * 1024


@pytest.fixture(autouse=True)
def local_storage(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> LocalStorage:
    store = LocalStorage(tmp_path)
    monkeypatch.setattr(storage_base, "get_storage", lambda: store)
    return store


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


def jpeg_with_gps() -> bytes:
    image = Image.new("RGB", (64, 48), "orange")
    exif = image.getexif()
    exif[ExifTags.Base.Make] = "TestCam"
    gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    gps[ExifTags.GPS.GPSLatitudeRef] = "N"
    gps[ExifTags.GPS.GPSLatitude] = (45.0, 30.0, 0.0)
    out = BytesIO()
    image.save(out, "JPEG", exif=exif)
    return out.getvalue()


def png() -> bytes:
    out = BytesIO()
    Image.new("RGB", (8, 8), "blue").save(out, "PNG")
    return out.getvalue()


def pdf(pages: int) -> bytes:
    document = pdfium.PdfDocument.new()
    for _ in range(pages):
        document.new_page(612, 792)
    out = BytesIO()
    document.save(out)
    document.close()
    return out.getvalue()


async def upload(
    client: httpx.AsyncClient,
    csrf: dict[str, str],
    *,
    file: tuple[str, bytes] | None = None,
    text: str | None = None,
    course_id: str | None = None,
    key: str | None = None,
) -> httpx.Response:
    files = {"file": (file[0], file[1], "application/octet-stream")} if file else None
    data = {k: v for k, v in {"text": text, "course_id": course_id}.items() if v is not None}
    headers = {**csrf, **({"idempotency-key": key} if key else {})}
    return await client.post("/api/captures", files=files, data=data or None, headers=headers)


async def test_images_are_stored_without_exif(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    original = jpeg_with_gps()
    assert Image.open(BytesIO(original)).getexif().get_ifd(ExifTags.IFD.GPSInfo)  # precondition
    r = await upload(client, csrf, file=("board.JPG", original))
    assert r.status_code == 202, r.text
    capture = r.json()
    assert (capture["kind"], capture["status"], capture["mime"]) == (
        "image",
        "received",
        "image/jpeg",
    )
    await assert_emitted("CaptureReceived", capture_id=capture["id"], kind="image")

    r = await client.get(f"/api/captures/{capture['id']}/file")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert r.headers["content-security-policy"] == "sandbox"
    assert r.headers["content-disposition"] == "inline"
    assert r.headers["cache-control"] == "private, max-age=300"
    stored = Image.open(BytesIO(r.content))
    assert stored.size == (64, 48)
    assert dict(stored.getexif()) == {}
    assert b"TestCam" not in r.content


async def test_pdfs_count_pages_and_stop_at_20(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    r = await upload(client, csrf, file=("outline.pdf", pdf(2)))
    assert r.status_code == 202, r.text
    assert (r.json()["kind"], r.json()["page_count"]) == ("pdf", 2)
    r = await upload(client, csrf, file=("long.pdf", pdf(21)))
    assert (r.status_code, r.json()["code"]) == (413, "payload_too_large")


async def test_text_captures(client: httpx.AsyncClient, csrf: dict[str, str]) -> None:
    r = await upload(client, csrf, text="  Midterm Feb 20, 6-8pm, H-110 (25%)  ")
    assert r.status_code == 202, r.text
    assert (r.json()["kind"], r.json()["mime"]) == ("text", "text/plain")
    detail = (await client.get(f"/api/captures/{r.json()['id']}")).json()
    assert detail["candidates"] == []
    assert (await client.get(f"/api/captures/{r.json()['id']}/file")).status_code == 404
    for bad in (
        {"text": "x" * 50_001},
        {"text": "   "},
        {"text": "both", "file": ("a.png", png())},
        {},
    ):
        r = await upload(client, csrf, **bad)  # pyright: ignore[reportArgumentType]
        assert (r.status_code, r.json()["code"]) == (422, "validation_error"), bad


async def test_oversize_and_mismatched_files(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    jpeg_header = jpeg_with_gps()[:64]
    r = await upload(client, csrf, file=("big.jpg", jpeg_header + bytes(15 * MB)))
    assert (r.status_code, r.json()["code"]) == (413, "payload_too_large")
    r = await upload(client, csrf, file=("huge.pdf", b"%PDF-1.7\n" + bytes(27 * MB)))
    assert (r.status_code, r.json()["code"]) == (
        413,
        "payload_too_large",
    )  # stops at the stream cap
    r = await upload(client, csrf, file=("photo.jpg", png()))
    assert (r.status_code, r.json()["code"]) == (415, "unsupported_media_type")
    r = await upload(client, csrf, file=("notes.pdf", b"just some text, not a PDF"))
    assert (r.status_code, r.json()["code"]) == (415, "unsupported_media_type")


async def test_same_idempotency_key_returns_the_same_capture(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    first = await upload(client, csrf, text="Quiz 2 on Friday", key="key-1")
    again = await upload(client, csrf, text="Quiz 2 on Friday", key="key-1")
    assert (first.status_code, again.status_code) == (202, 202)
    assert again.json()["id"] == first.json()["id"]
    async with transaction() as db:
        received = await db.scalar(
            select(func.count()).where(
                EventRow.type == "CaptureReceived",
                EventRow.payload["capture_id"].astext == first.json()["id"],
            )
        )
    assert received == 1
    other = await upload(client, csrf, text="Quiz 2 on Friday", key="key-2")
    assert other.json()["id"] != first.json()["id"]


async def test_listing_courses_and_user_scoping(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle
) -> None:
    course = (
        await client.post(
            "/api/courses", json={"code": "SOEN 6441", "term": "2027-winter"}, headers=csrf
        )
    ).json()
    ids = [
        (await upload(client, csrf, text=f"Lab {n}", course_id=course["id"])).json()["id"]
        for n in range(3)
    ]
    page = (await client.get("/api/captures", params={"limit": 2})).json()
    assert [c["id"] for c in page["items"]] == ids[:0:-1]
    rest = (
        await client.get("/api/captures", params={"limit": 2, "cursor": page["next_cursor"]})
    ).json()
    assert ([c["id"] for c in rest["items"]], rest["next_cursor"]) == ([ids[0]], None)
    assert {c["course_id"] for c in page["items"]} == {course["id"]}

    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        assert (await other.get(f"/api/captures/{ids[0]}")).status_code == 404
        assert (await other.get(f"/api/captures/{ids[0]}/file")).status_code == 404
        assert (await other.get("/api/captures")).json()["items"] == []
        r = await upload(other, other_csrf, text="mine", course_id=course["id"])
        assert r.status_code == 404


async def test_chunked_uploads_stop_at_the_stream_cap(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    sent = 0

    async def body() -> AsyncIterator[
        bytes
    ]:  # no Content-Length: only the byte count while streaming can stop it
        nonlocal sent
        yield b'--b\r\nContent-Disposition: form-data; name="file"; filename="x.pdf"\r\n\r\n'
        yield b"%PDF-1.7\n"
        for _ in range(40):
            sent += 1
            yield bytes(MB)
        yield b"\r\n--b--\r\n"

    headers = {**csrf, "content-type": "multipart/form-data; boundary=b"}
    r = await client.post("/api/captures", content=body(), headers=headers)
    assert (r.status_code, r.json()["code"]) == (413, "payload_too_large")
    assert sent < 40  # reading stopped early


async def test_uploads_are_limited_to_60_an_hour_per_user(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    user_id = (await client.get("/api/me")).json()["user"]["id"]
    for _ in range(60):
        ratelimit.hit(ratelimit.CAPTURES, "captures", user_id)
    r = await client.post("/api/captures", data={"text": "Quiz Friday"}, headers=csrf)
    assert (r.status_code, r.json()["code"]) == (429, "rate_limited")
    assert int(r.headers["retry-after"]) > 0
