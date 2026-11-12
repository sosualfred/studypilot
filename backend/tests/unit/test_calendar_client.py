"""Which Google Calendar failures DBOS steps retry (INTEGRATIONS.md 2.7)."""

import httpx
import pytest

from studypilot.calendar.google_client import CalendarApiError, is_transient
from studypilot.core.errors import CalendarNotConnected, UpstreamUnavailable


@pytest.mark.parametrize(
    ("error", "retry"),
    [
        (CalendarApiError(429, None), True),
        (CalendarApiError(503, "backendError"), True),
        (CalendarApiError(403, "rateLimitExceeded"), True),
        (CalendarApiError(403, "userRateLimitExceeded"), True),
        (CalendarApiError(403, "forbidden"), False),
        (CalendarApiError(400, "invalid"), False),
        (httpx.ConnectError("down"), True),
        (UpstreamUnavailable(), True),
        (CalendarNotConnected(), False),
        (ValueError("bug"), False),
    ],
)
def test_is_transient(error: BaseException, retry: bool) -> None:
    assert is_transient(error) is retry
