"""Google Calendar API v3 over httpx (INTEGRATIONS.md 2.7).

The client refreshes the access token once on a 401. Everything else that is transient
(429, 5xx, 403 rate limits, network errors) is retried by the calling DBOS step:
`@DBOS.step(retries_allowed=True, max_attempts=5, should_retry=is_transient)`.
"""

from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx

from studypilot.auth.service import google_access_token
from studypilot.core.errors import UpstreamUnavailable

API = "https://www.googleapis.com/calendar/v3"
RATE_LIMIT_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})


class CalendarApiError(Exception):
    def __init__(self, status: int, reason: str | None) -> None:
        super().__init__(f"Google Calendar API returned {status} {reason}")
        self.status = status
        self.reason = reason


def is_transient(error: BaseException) -> bool:
    if isinstance(error, CalendarApiError):
        rate_limited = error.status == 403 and error.reason in RATE_LIMIT_REASONS
        return error.status == 429 or error.status >= 500 or rate_limited
    return isinstance(error, httpx.TransportError | UpstreamUnavailable)


def calendar_path(calendar_id: str) -> str:
    return f"/calendars/{quote(calendar_id, safe='')}"


def _reason(response: httpx.Response) -> str | None:
    try:
        return response.json()["error"]["errors"][0]["reason"]
    except (ValueError, KeyError, IndexError, TypeError):
        return None


async def request(
    user_id: UUID, method: str, path: str, *, json: dict[str, Any] | None = None
) -> httpx.Response:
    """Returns 2xx and 404 responses (callers decide what a 404 means); raises CalendarApiError."""
    token = await google_access_token(user_id)
    async with httpx.AsyncClient(base_url=API, timeout=20) as client:
        response = await client.request(
            method, path, json=json, headers={"Authorization": f"Bearer {token}"}
        )
        if response.status_code == 401:  # revoked or expired early: refresh once
            token = await google_access_token(user_id, force_refresh=True)
            response = await client.request(
                method, path, json=json, headers={"Authorization": f"Bearer {token}"}
            )
    if response.is_success or response.status_code == 404:
        return response
    raise CalendarApiError(response.status_code, _reason(response))
