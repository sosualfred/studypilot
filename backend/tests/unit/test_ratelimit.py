"""Rate limits and the sign-in block (AUTH_SECURITY.md 10, API.md 8)."""

import pytest

from studypilot.core import ratelimit
from studypilot.core.errors import RateLimited


def retry_after(exc: pytest.ExceptionInfo[RateLimited]) -> int:
    return int(exc.value.headers["Retry-After"])


def test_a_full_window_refuses_with_retry_after_and_keys_are_separate() -> None:
    for _ in range(10):
        ratelimit.hit(ratelimit.AUTH, "auth", "1.1.1.1")
    with pytest.raises(RateLimited) as exc:
        ratelimit.hit(ratelimit.AUTH, "auth", "1.1.1.1")
    assert 0 < retry_after(exc) <= 60
    ratelimit.hit(ratelimit.AUTH, "auth", "2.2.2.2")
    ratelimit.hit(ratelimit.CAPTURES, "captures", "1.1.1.1")


def test_more_than_20_denied_sign_ins_block_the_ip_for_15_minutes() -> None:
    for _ in range(20):
        ratelimit.sign_in_denied("1.1.1.1")
    ratelimit.auth_call("1.1.1.1")  # 20 denials: not blocked yet
    ratelimit.sign_in_denied("1.1.1.1")
    with pytest.raises(RateLimited) as exc:
        ratelimit.auth_call("1.1.1.1")
    assert 840 < retry_after(exc) <= 900
    ratelimit.auth_call("2.2.2.2")
