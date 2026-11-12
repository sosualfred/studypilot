"""Server-side sessions (AUTH_SECURITY.md 5). The cookie holds a random token, the database its
sha256. The CSRF token is an HMAC of the session token, so /api/me can return it again later."""

import hashlib
import hmac
from base64 import urlsafe_b64encode
from datetime import timedelta
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response

from studypilot.auth.google import random_token, sha256
from studypilot.auth.models import UserSession
from studypilot.core.time import utc_now

SESSION_COOKIE = "__Host-sp_session"
OAUTH_COOKIE = "__Host-sp_oauth"
IDLE = timedelta(days=14)
ABSOLUTE = timedelta(days=30)
SLIDE_EVERY = timedelta(minutes=5)


def csrf_token_for(session_token: str) -> str:
    mac = hmac.new(session_token.encode(), b"csrf", hashlib.sha256).digest()
    return urlsafe_b64encode(mac).rstrip(b"=").decode()


def create(db: AsyncSession, user_id: UUID, *, ip: str | None, user_agent: str | None) -> str:
    """Add a session and return the cookie value, which is never stored."""
    token, now = random_token(), utc_now()
    row = UserSession(
        user_id=user_id,
        token_hash=sha256(token),
        csrf_token_hash=sha256(csrf_token_for(token)),
        last_seen_at=now,
        idle_expires_at=now + IDLE,
        absolute_expires_at=now + ABSOLUTE,
        ip=ip,
        user_agent=user_agent,
    )
    db.add(row)
    return token


async def lookup(db: AsyncSession, token: str) -> UserSession | None:
    """A live session for this cookie value, slid forward at most every 5 minutes."""
    now = utc_now()
    row = await db.scalar(
        select(UserSession).where(
            UserSession.token_hash == sha256(token),
            UserSession.revoked_at.is_(None),
            UserSession.idle_expires_at > now,
            UserSession.absolute_expires_at > now,
        )
    )
    if row is not None and now - row.last_seen_at >= SLIDE_EVERY:
        row.last_seen_at = now
        row.idle_expires_at = min(now + IDLE, row.absolute_expires_at)
    return row


def revoke(row: UserSession, reason: str) -> None:
    row.revoked_at = utc_now()
    row.revoked_reason = reason


async def revoke_token(db: AsyncSession, token: str, reason: str) -> None:
    await db.execute(
        update(UserSession)
        .where(UserSession.token_hash == sha256(token), UserSession.revoked_at.is_(None))
        .values(revoked_at=func.now(), revoked_reason=reason)
    )


async def revoke_all(db: AsyncSession, user_id: UUID, reason: str) -> None:
    await db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
        .values(revoked_at=func.now(), revoked_reason=reason)
    )


def set_cookie(response: Response, name: str, value: str, max_age: timedelta) -> None:
    response.set_cookie(
        name,
        value,
        max_age=int(max_age.total_seconds()),
        path="/",
        secure=True,
        httponly=True,
        samesite="lax",
    )


def clear_cookie(response: Response, name: str) -> None:
    response.delete_cookie(name, path="/", secure=True, httponly=True, samesite="lax")
