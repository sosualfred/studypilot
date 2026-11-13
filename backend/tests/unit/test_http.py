"""safe_fetch (AUTH_SECURITY.md 13) and the names files from links get (API.md 4)."""

import httpx
import pytest
import respx

from studypilot.api.links import link_filename
from studypilot.core import http
from studypilot.core.errors import PayloadTooLarge, ValidationFailed
from studypilot.core.http import Fetched, is_public, safe_fetch

PUBLIC = "93.184.215.14"
DNS = {"files.example.com": [PUBLIC], "inside.example.com": ["10.0.0.7"]}


@pytest.fixture(autouse=True)
def dns(monkeypatch: pytest.MonkeyPatch) -> None:
    async def resolve(host: str, _port: int) -> list[str]:
        return DNS.get(host, [host])  # an IP resolves to itself

    monkeypatch.setattr(http, "resolve", resolve)


@pytest.mark.parametrize(
    ("ip", "public"),
    [
        ("8.8.8.8", True),
        ("2606:4700::1111", True),
        ("10.0.0.1", False),
        ("127.0.0.1", False),
        ("::1", False),
        ("169.254.169.254", False),  # cloud metadata
        ("100.64.0.1", False),  # CGNAT
        ("fd00::1", False),
        ("224.0.0.1", False),
        ("::ffff:127.0.0.1", False),
        ("0.0.0.0", False),  # noqa: S104 - a test value, nothing binds
    ],
)
def test_is_public(ip: str, public: bool) -> None:
    assert is_public(ip) is public


async def test_fetches_from_the_checked_address_with_tls_for_the_host() -> None:
    with respx.mock as mock:
        route = mock.get(host=PUBLIC, path="/f").respond(
            200,
            content=b"%PDF-1.7 tiny",
            headers={
                "content-type": "application/pdf; qs=1",
                "content-disposition": "inline; filename*=UTF-8''r%C3%A9sum%C3%A9.pdf",
            },
        )
        got = await safe_fetch("https://files.example.com/f?sig=abc#frag")
    request = route.calls.last.request
    assert request.headers["host"] == "files.example.com"
    assert request.extensions["sni_hostname"] == "files.example.com"
    assert "cookie" not in request.headers
    assert "authorization" not in request.headers
    assert request.url.query == b"sig=abc"
    assert got == Fetched(
        "https://files.example.com/f?sig=abc#frag",
        "application/pdf",
        "résumé.pdf",
        b"%PDF-1.7 tiny",
    )


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("http://files.example.com/f", "Only https links"),
        ("https://inside.example.com/f", "private or local"),
        ("https://127.0.0.1/f", "private or local"),
        ("files.example.com/f", "Only https links"),
    ],
)
async def test_refuses(url: str, message: str) -> None:
    with pytest.raises(ValidationFailed, match=message) as e:
        await safe_fetch(url)
    assert e.value.errors == [{"field": "url", "message": e.value.detail}]


async def test_refuses_a_host_with_any_private_address() -> None:
    DNS["mixed.example.com"] = [PUBLIC, "127.0.0.1"]
    with pytest.raises(ValidationFailed, match="private or local"):
        await safe_fetch("https://mixed.example.com/f")


async def test_checks_each_redirect() -> None:
    with respx.mock as mock:
        mock.get(host=PUBLIC, path="/a").respond(302, headers={"location": "/b"})
        mock.get(host=PUBLIC, path="/b").respond(
            301, headers={"location": "https://inside.example.com/c"}
        )
        with pytest.raises(ValidationFailed, match="private or local"):
            await safe_fetch("https://files.example.com/a")
        mock.get(host=PUBLIC, path="/loop").respond(302, headers={"location": "/loop"})
        with pytest.raises(ValidationFailed, match="too many"):
            await safe_fetch("https://files.example.com/loop")
        mock.get(host=PUBLIC, path="/http").respond(
            302, headers={"location": "http://files.example.com/x"}
        )
        with pytest.raises(ValidationFailed, match="Only https"):
            await safe_fetch("https://files.example.com/http")


async def test_follows_a_redirect_to_the_file() -> None:
    with respx.mock as mock:
        mock.get(host=PUBLIC, path="/a").respond(303, headers={"location": "/b.pdf"})
        mock.get(host=PUBLIC, path="/b.pdf").respond(200, content=b"%PDF-")
        got = await safe_fetch("https://files.example.com/a")
    assert (got.url, got.data) == ("https://files.example.com/b.pdf", b"%PDF-")


async def test_caps_the_size_while_reading() -> None:
    with respx.mock as mock:
        mock.get(host=PUBLIC, path="/declared").respond(200, headers={"content-length": "11"})
        mock.get(host=PUBLIC, path="/streamed").respond(
            200,
            stream=httpx.ByteStream(b"x" * 11),  # no content-length
        )
        for path in ("declared", "streamed"):
            with pytest.raises(PayloadTooLarge):
                await safe_fetch(f"https://files.example.com/{path}", max_bytes=10)


async def test_explains_an_error_status() -> None:
    with respx.mock as mock:
        mock.get(host=PUBLIC, path="/gone").respond(403)
        mock.get(host=PUBLIC, path="/down").respond(502)
        with pytest.raises(ValidationFailed, match="sign-in or has expired"):
            await safe_fetch("https://files.example.com/gone")
        with pytest.raises(ValidationFailed, match=r"error \(502\)"):
            await safe_fetch("https://files.example.com/down")


@pytest.mark.parametrize(
    ("url", "content_type", "disposition", "data", "name"),
    [
        ("https://h.example/x/0085b5", "application/pdf", "Outline.pdf", b"", "Outline.pdf"),
        ("https://h.example/x/week%203.pptx", None, None, b"", "week 3.pptx"),
        ("https://h.example/x/0085b5", "application/octet-stream", None, b"%PDF-1.4", "0085b5.pdf"),
        ("https://h.example/syllabus", "text/html", None, b"<html>", "syllabus.html"),
        ("https://www.prof.example/", "text/html", None, b"<html>", "prof.example.html"),
        ("https://h.example/f", None, "..\\..\\evil\x07.md", b"", "evil .md"),
        (
            "https://h.example/a/b",
            "text/html",
            None,
            b"<title>A &amp; B / Fall</title>",
            "A & B Fall.html",
        ),
        (
            "https://h.example/x.html",
            "text/html",
            None,
            b"<TITLE>\n Lecture 3.2\n</TITLE>",
            "Lecture 3.2.html",
        ),
    ],
)
def test_link_filename(
    url: str, content_type: str | None, disposition: str | None, data: bytes, name: str
) -> None:
    assert link_filename(Fetched(url, content_type, disposition, data)) == name
