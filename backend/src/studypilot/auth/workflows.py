"""Hourly purge of expired sessions and OAuth states (AUTH_SECURITY.md 5, DATA_MODEL.md
retention). The worker schedules it."""

from datetime import datetime

import structlog
from dbos import DBOS
from sqlalchemy import delete, func, or_

from studypilot.auth.models import OAuthState, UserSession
from studypilot.core.db import transaction

log = structlog.get_logger("studypilot.auth")


@DBOS.step()
async def purge_expired_rows() -> tuple[int, int]:
    """Delete sessions past either expiry, revoked ones included once their idle expiry passes
    (at most 14 days after revocation), and OAuth states past theirs, used or not."""
    async with transaction() as db:
        sessions = await db.scalars(
            delete(UserSession)
            .where(
                or_(
                    UserSession.idle_expires_at < func.now(),
                    UserSession.absolute_expires_at < func.now(),
                )
            )
            .returning(UserSession.id)
        )
        states = await db.scalars(
            delete(OAuthState).where(OAuthState.expires_at < func.now()).returning(OAuthState.state)
        )
        return len(sessions.all()), len(states.all())


@DBOS.workflow()
async def purge_expired(scheduled_at: datetime, context: object) -> None:
    sessions, states = await purge_expired_rows()
    log.info("auth_purged", sessions=sessions, oauth_states=states)
