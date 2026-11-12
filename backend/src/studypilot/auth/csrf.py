"""CSRF (AUTH_SECURITY.md 6): an Origin check on every unsafe request (a router dependency) and
the synchronizer token, checked by `CurrentUser` against the session's stored hash."""

import hmac
from urllib.parse import urlsplit

from fastapi import Request

from studypilot.auth.google import sha256
from studypilot.core.config import get_settings
from studypilot.core.errors import CsrfFailed

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _origin(url: str) -> str | None:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None


async def check_origin(request: Request) -> None:
    """Unsafe methods need `Origin` (else the `Referer` origin) equal to SP_BASE_URL."""
    if request.method not in UNSAFE_METHODS:
        return
    origin = request.headers.get("origin") or _origin(request.headers.get("referer", ""))
    if origin != get_settings().base_url.rstrip("/"):
        raise CsrfFailed()


def check_token(request: Request, csrf_token_hash: bytes) -> None:
    sent = request.headers.get("x-csrf-token", "")
    if not hmac.compare_digest(sha256(sent), csrf_token_hash):
        raise CsrfFailed()
