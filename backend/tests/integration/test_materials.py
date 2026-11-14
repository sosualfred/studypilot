"""Material upload, listing, edits, streaming and archiving (M-04)."""

import zipfile
from io import BytesIO
from pathlib import Path

import httpx
import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]
import pytest

from studypilot.materials.uploads import DOCX, MACROS, PPTX, TYPES
from studypilot.storage import base as storage_base
from studypilot.storage.local import LocalStorage

from .events_harness import assert_emitted, assert_not_emitted
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other

MAIN = "application/vnd.openxmlformats-officedocument.{}.main+xml"


@pytest.fixture(autouse=True)
def store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    local = LocalStorage(tmp_path)
    monkeypatch.setattr(storage_base, "get_storage", lambda: local)


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


def office(part: str, extra: dict[str, bytes]) -> bytes:
    out = BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("[Content_Types].xml", f'<Types><Override ContentType="{MAIN.format(part)}"/>')
        for name, data in extra.items():
            z.writestr(name, data)
    return out.getvalue()


def pdf(pages: int) -> bytes:
    document = pdfium.PdfDocument.new()
    for _ in range(pages):
        document.new_page(612, 792)
    out = BytesIO()
    document.save(out)
    document.close()
    return out.getvalue()


async def new_course(client: httpx.AsyncClient, csrf: dict[str, str]) -> str:
    body = {"code": "SOEN 6461", "term": "2026-fall"}
    return (await client.post("/api/courses", json=body, headers=csrf)).json()["id"]


async def upload(
    client: httpx.AsyncClient,
    csrf: dict[str, str],
    course: str,
    name: str,
    data: bytes,
    **fields: str,
) -> httpx.Response:
    return await client.post(
        f"/api/courses/{course}/materials",
        files={"file": (name, data, "application/octet-stream")},
        data={"kind": "lecture", **fields},
        headers=csrf,
    )


async def test_each_type_is_stored_listed_and_streamed_back(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    course = await new_course(client, csrf)
    deck = office("presentationml.presentation", {"ppt/slides/slide1.xml": b"<p/>"})
    files = [
        ("Week 1.pdf", pdf(2), "application/pdf", 2),
        ("Week 2.pptx", deck, PPTX, 1),
        ("Notes.docx", office("wordprocessingml.document", {}), DOCX, None),
        ("summary.md", "# Résumé\n".encode(), "text/markdown", None),
        ("Visitor.java", b"class Visitor {}", "text/x-java", None),
    ]
    ids: list[str] = []
    for name, data, mime, pages in files:
        r = await upload(client, csrf, course, name, data)
        assert r.status_code == 202, r.text
        got = r.json()
        assert (got["mime"], got["page_count"], got["status"]) == (mime, pages, "uploaded")
        assert (got["title"], got["size_bytes"]) == (Path(name).stem, len(data))
        await assert_emitted(
            "MaterialUploaded", material_id=got["id"], course_id=course, kind="lecture", mime=mime
        )
        ids.append(got["id"])

    listed = (await client.get(f"/api/courses/{course}/materials")).json()
    assert [m["id"] for m in listed] == ids[::-1]  # newest first

    r = await client.get(f"/api/materials/{ids[3]}/file")
    assert (r.status_code, r.content) == (200, "# Résumé\n".encode())
    assert r.headers["content-type"] == "text/markdown; charset=utf-8"
    assert r.headers["content-security-policy"] == "sandbox"
    assert r.headers["content-disposition"] == "inline"
    assert (await client.get(f"/api/materials/{ids[0]}/file")).content == files[0][1]
    # A PDF page is rendered the first time it is asked for (M-08); a slide never is.
    r = await client.get(f"/api/materials/{ids[0]}/file", params={"page": 2})
    assert (r.status_code, r.headers["content-type"]) == (200, "image/png")
    r = await client.get(f"/api/materials/{ids[1]}/file", params={"page": 1})
    assert (r.status_code, r.json()["detail"]) == (404, "The file is missing.")
    r = await client.get(f"/api/materials/{ids[0]}/file", params={"page": 3})
    assert (r.status_code, r.json()["detail"]) == (404, "No such page.")

    r = await upload(client, csrf, course, "x.pdf", pdf(1), title="  Midterm review  ")
    assert r.json()["title"] == "Midterm review"


async def test_macros_wrong_types_and_bad_fields_are_refused(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    course = await new_course(client, csrf)
    deck = office("presentationml.presentation", {})
    hidden = office("wordprocessingml.document", {"word/vbaProject.bin": b"x"})
    for name, data, detail in [
        ("deck.pptm", deck, MACROS),
        ("notes.docx", hidden, MACROS),
        ("tool.exe", b"MZ", TYPES),
    ]:
        r = await upload(client, csrf, course, name, data)
        assert (r.status_code, r.json()["detail"]) == (415, detail)

    def field(r: httpx.Response) -> tuple[int, str]:
        return r.status_code, r.json()["errors"][0]["field"]

    assert field(await upload(client, csrf, course, "a.md", b"x", kind="")) == (422, "kind")
    assert field(await upload(client, csrf, course, "a.md", b"x", kind="slides")) == (422, "kind")
    lecture = await upload(client, csrf, course, "a.md", b"x", assignment_status="active")
    assert field(lecture) == (422, "assignment_status")
    r = await client.post(
        f"/api/courses/{course}/materials", data={"kind": "lecture"}, headers=csrf
    )
    assert field(r) == (422, "file")


async def test_assignments_have_a_status_and_submitting_emits_an_event(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    course = await new_course(client, csrf)
    r = await upload(client, csrf, course, "A1.pdf", pdf(1), kind="assignment")
    material = r.json()
    assert material["assignment_status"] == "active"
    url = f"/api/materials/{material['id']}"

    async def patch(body: dict[str, str]) -> httpx.Response:
        return await client.patch(url, json=body, headers=csrf)

    await assert_not_emitted("AssignmentSubmitted", material_id=material["id"])
    assert (await patch({"assignment_status": "submitted"})).json()["assignment_status"] == (
        "submitted"
    )
    await assert_emitted("AssignmentSubmitted", material_id=material["id"], course_id=course)

    moved = (await patch({"kind": "worked_example", "title": "A1 solution"})).json()
    assert (moved["kind"], moved["assignment_status"], moved["title"]) == (
        "worked_example",
        None,
        "A1 solution",
    )
    r = await patch({"assignment_status": "active"})
    assert (r.status_code, r.json()["errors"][0]["field"]) == (422, "assignment_status")
    assert (await patch({"kind": "assignment"})).json()["assignment_status"] == "active"


async def test_materials_are_scoped_need_csrf_and_archive(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle
) -> None:
    course = await new_course(client, csrf)
    material = (await upload(client, csrf, course, "w.md", b"# w")).json()
    url = f"/api/materials/{material['id']}"
    assert (await upload(client, {}, course, "w.md", b"# w")).status_code == 403
    assert (await client.patch(url, json={"title": "x"})).status_code == 403

    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        assert (await upload(other, other_csrf, course, "w.md", b"# w")).status_code == 404
        assert (await other.get(f"/api/courses/{course}/materials")).status_code == 404
        assert (await other.get(url)).status_code == 404
        assert (await other.get(f"{url}/file")).status_code == 404
        assert (await other.patch(url, json={"title": "x"}, headers=other_csrf)).status_code == 404
        assert (await other.delete(url, headers=other_csrf)).status_code == 404

    assert (await client.delete(url, headers=csrf)).status_code == 204
    assert (await client.get(url)).status_code == 404
    assert (await client.get(f"/api/courses/{course}/materials")).json() == []
