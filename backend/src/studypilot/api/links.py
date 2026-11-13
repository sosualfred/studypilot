"""Files from links (API.md 4). The browser may not read another site's file, so the server
fetches it and hands it back; the upload box then sends it like a dropped file, through the
usual checks. ponytail: the file crosses the network twice; import on the server if large files
over mobile data matter."""

import html
import mimetypes
import re
from pathlib import PurePosixPath
from urllib.parse import quote, unquote

import filetype  # pyright: ignore[reportMissingTypeStubs]
import httpx
from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from studypilot.auth.deps import CurrentUser
from studypilot.core import ratelimit
from studypilot.core.http import Fetched, bad_link, safe_fetch
from studypilot.materials.uploads import MATERIAL_MAX_BYTES

router = APIRouter(tags=["links"])
HAS_EXTENSION = re.compile(r"\.[A-Za-z0-9]{1,5}$")
UNSAFE = re.compile(r"[\x00-\x1f\x7f/\\]+")  # control characters and path separators
TITLE = re.compile(rb"<title[^>]*>(.*?)</title", re.IGNORECASE | re.DOTALL)
# ponytail: a sign-in page is spotted by its address (Moodle's /login/, Microsoft's and Google's
# sign-in hosts); a site that shows one at the link itself gets through as a web page.
SIGN_IN = re.compile(r"log-?in|sign-?in", re.IGNORECASE)
HTML = {"text/html", "application/xhtml+xml"}
FILE_RESPONSE: dict[int | str, dict[str, object]] = {
    200: {
        "description": "The file, as an attachment named in Content-Disposition",
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


class LinkIn(BaseModel):
    url: str = Field(min_length=1, max_length=4096)  # signed links run long


def _clean(name: str) -> str:
    return " ".join(UNSAFE.sub(" ", name).split())


def page_title(data: bytes) -> str:
    """A web page's <title>, read from its first 64 KB."""
    found = TITLE.search(data[:65536])
    return _clean(html.unescape(found.group(1).decode("utf-8", "replace")))[:150] if found else ""


def link_filename(fetched: Fetched) -> str:
    """Content-Disposition's name, else a web page's title, else the link's last path segment,
    else its host. A name without an extension gets one from the bytes, else from the content
    type."""
    url = httpx.URL(fetched.url)
    named = _clean(re.split(r"[/\\]", fetched.filename or "")[-1])
    segment = _clean(unquote(url.path.rsplit("/", 1)[-1]))
    host = url.host.removeprefix("www.")
    if not named and fetched.content_type in HTML:
        title = page_title(fetched.data) or PurePosixPath(segment).stem or host
        return f"{title}.html"
    named = named or segment
    if HAS_EXTENSION.search(named):
        return named
    sniffed: str | None = filetype.guess_extension(fetched.data)  # pyright: ignore[reportUnknownMemberType]
    ext = sniffed or (mimetypes.guess_extension(fetched.content_type or "") or "").lstrip(".")
    stem = named or host
    return f"{stem}.{ext}" if ext else stem


@router.post("/links:fetch", response_class=Response, responses=FILE_RESPONSE)
async def fetch_link(auth: CurrentUser, link: LinkIn) -> Response:
    """The file at an https link, for an upload box: up to 50 MB, from a public address, with
    at most 3 redirects. 422 (field `url`) for a link that cannot be fetched or opens a sign-in
    page, 413 past 50 MB. Nothing is stored."""
    ratelimit.hit(ratelimit.LINKS, "links", str(auth.user.id))
    fetched = await safe_fetch(link.url, max_bytes=MATERIAL_MAX_BYTES)
    url = httpx.URL(fetched.url)
    if fetched.content_type in HTML and SIGN_IN.search(f"{url.host}{url.path}"):
        raise bad_link(
            "That link opens a sign-in page. Open the file in your browser and copy its own "
            "link, or download it and upload the file."
        )
    name = link_filename(fetched)
    return Response(
        fetched.data,
        media_type=mimetypes.guess_type(name)[0] or "application/octet-stream",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
    )
