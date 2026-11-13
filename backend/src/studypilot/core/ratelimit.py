"""Moving-window rate limits, in memory (AUTH_SECURITY.md 10, API.md 8). Keys are the client IP
for /api/auth/* and the user ID otherwise. A full window raises RateLimited with Retry-After."""

import math
import time

from limits import RateLimitItem, parse
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter

from studypilot.core.errors import RateLimited

AUTH = parse("10/minute")  # /api/auth/*, per IP
CAPTURES = parse("60/hour")  # capture uploads, per user
AI = parse("120/hour")  # AI-triggering POSTs, per user
LINKS = parse("60/hour")  # link fetches, per user
DENIED_SIGN_INS = parse("20/hour")  # per IP; the next one blocks the IP
BLOCKED = parse("1/15minutes")  # an entry here blocks /api/auth/* for its IP

# ponytail: per process, so the API's 2 uvicorn workers allow up to twice each limit. V2's Redis
# storage makes them exact. Calls are in-memory and lock briefly, so sync calls are fine in async.
storage = MemoryStorage()
_limiter = MovingWindowRateLimiter(storage)


def _limited(item: RateLimitItem, *key: str) -> RateLimited:
    reset, _ = _limiter.get_window_stats(item, *key)
    return RateLimited(headers={"Retry-After": str(max(1, math.ceil(reset - time.time())))})


def hit(item: RateLimitItem, *key: str) -> None:
    """Count one call for `key`, or raise when its window is full (the refused call is not
    counted)."""
    if not _limiter.hit(item, *key):
        raise _limited(item, *key)


def auth_call(ip: str) -> None:
    """Every /api/auth/* call: refused while the IP is blocked, then counted."""
    if not _limiter.test(BLOCKED, "blocked", ip):
        raise _limited(BLOCKED, "blocked", ip)
    hit(AUTH, "auth", ip)


def sign_in_denied(ip: str) -> None:
    """More than 20 denied sign-ins from one IP in an hour block it for 15 minutes."""
    if not _limiter.hit(DENIED_SIGN_INS, "denied", ip):
        _limiter.hit(BLOCKED, "blocked", ip)
