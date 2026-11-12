"""Request dependencies: the signed-in user (AUTH_SECURITY.md 5 and 9)."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.auth import sessions
from studypilot.auth.csrf import UNSAFE_METHODS, check_token
from studypilot.auth.models import User, UserSession, UserStatus
from studypilot.core.db import get_session
from studypilot.core.errors import Unauthenticated

DB = Annotated[AsyncSession, Depends(get_session)]


@dataclass(frozen=True)
class Auth:
    user: User
    session: UserSession
    token: str  # the session cookie value; never log it


async def current_user(request: Request, db: DB) -> Auth:
    """401 without a live session. Unsafe methods also need the CSRF token."""
    token = request.cookies.get(sessions.SESSION_COOKIE)
    if not token:
        raise Unauthenticated()
    async with db.begin():
        row = await sessions.lookup(db, token)
        user = await db.get(User, row.user_id) if row else None
    if row is None or user is None or user.status != UserStatus.active:
        raise Unauthenticated()
    if request.method in UNSAFE_METHODS:
        check_token(request, row.csrf_token_hash)
    return Auth(user, row, token)


CurrentUser = Annotated[Auth, Depends(current_user)]


def client_meta(request: Request) -> dict[str, str | None]:
    """IP and user agent for sessions and the audit log."""
    agent = request.headers.get("user-agent")
    return {
        "ip": request.client.host if request.client else None,
        "user_agent": agent[:512] if agent else None,
    }
