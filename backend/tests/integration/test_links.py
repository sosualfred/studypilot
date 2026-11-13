"""POST /api/links:fetch (API.md 4): a linked file comes back as an attachment for the upload
box, and a sign-in page is refused."""

import httpx
import pytest

from studypilot.core import http

from .google_fake import FakeGoogle, sign_in

PUBLIC = "93.184.215.14"


@pytest.fixture(autouse=True)
def dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(_host: str, _port: int) -> list[str]:
        return [PUBLIC]

    monkeypatch.setattr(http, "resolve", resolve)


async def test_fetch_link(client: httpx.AsyncClient, fake_google: FakeGoogle) -> None:
    link = {"url": "https://d1.cloudfront.example/00/85/abc?Signature=s#objectfs-origin=/x.pdf"}
    assert (await client.post("/api/links:fetch", json=link)).status_code in (401, 403)
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    fake_google.mock.get(host=PUBLIC, path="/00/85/abc").respond(
        200,
        content=b"%PDF-1.4 outline",
        headers={
            "content-type": "application/pdf",
            "content-disposition": 'inline;filename="260911 - Course Outline.pdf"',
        },
    )
    response = await client.post("/api/links:fetch", json=link, headers=csrf)
    assert response.status_code == 200
    assert response.content == b"%PDF-1.4 outline"
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == (
        "attachment; filename*=UTF-8''260911%20-%20Course%20Outline.pdf"
    )

    fake_google.mock.get(host=PUBLIC, path="/mod/resource/view.php").respond(
        303, headers={"location": "/login/index.php"}
    )
    fake_google.mock.get(host=PUBLIC, path="/login/index.php").respond(
        200, html="<html><title>Log in</title></html>"
    )
    moodle = {"url": "https://moodle.example.edu/mod/resource/view.php?id=1"}
    response = await client.post("/api/links:fetch", json=moodle, headers=csrf)
    assert response.status_code == 422
    assert "sign-in page" in response.json()["detail"]
    assert response.json()["errors"][0]["field"] == "url"
