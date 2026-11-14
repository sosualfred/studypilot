"""Auth public functions for other modules: users and the Google calendar credential
(AUTH_SECURITY.md 4 and 8). Tokens are AES-GCM encrypted with AAD bound to the row."""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.auth import google
from studypilot.auth.events import CalendarConnected, CalendarDisconnected
from studypilot.auth.google import GoogleError
from studypilot.auth.models import (
    AuditLog,
    CredentialPurpose,
    CredentialStatus,
    OAuthCredential,
    Provider,
    User,
    UserSettings,
)
from studypilot.auth.schemas import StyleSettings
from studypilot.core.crypto import get_keyring, row_aad
from studypilot.core.db import transaction
from studypilot.core.errors import CalendarNotConnected, UpstreamUnavailable
from studypilot.core.ids import new_id
from studypilot.core.time import utc_now
from studypilot.events import Actor, emit, new_event

log = structlog.get_logger("studypilot.auth")
EXPIRY_MARGIN = timedelta(seconds=60)
DEFAULT_RETENTION = Decimal("0.90")  # user_settings.desired_retention default


async def user_timezone(db: AsyncSession, user_id: UUID) -> str:
    return (await db.get_one(User, user_id)).timezone


async def style_settings(db: AsyncSession, user_id: UUID) -> StyleSettings:
    """How generated text is written for the user (`user_settings.style`)."""
    row = await db.get(UserSettings, user_id)
    return row.style if row else StyleSettings()


async def desired_retention(db: AsyncSession, user_id: UUID) -> Decimal:
    """The recall rate FSRS schedules reviews for (`user_settings.desired_retention`)."""
    row = await db.get(UserSettings, user_id)
    return row.desired_retention if row else DEFAULT_RETENTION


async def calendar_credential(db: AsyncSession, user_id: UUID) -> OAuthCredential | None:
    return await db.scalar(
        select(OAuthCredential).where(
            OAuthCredential.user_id == user_id,
            OAuthCredential.provider == Provider.google,
            OAuthCredential.purpose == CredentialPurpose.calendar,
        )
    )


async def calendar_status(db: AsyncSession, user_id: UUID) -> CredentialStatus | None:
    credential = await calendar_credential(db, user_id)
    return credential.status if credential else None


def _aad(cred: OAuthCredential, column: str) -> str:
    return row_aad("oauth_credentials", column, cred.user_id, cred.id)


def store_tokens(
    cred: OAuthCredential,
    refresh_token: str,
    access_token: str | None = None,
    access_expires_at: datetime | None = None,
) -> None:
    """Encrypt both tokens with the active key, so the row's key_id covers both."""
    ring = get_keyring()
    refresh = ring.encrypt(refresh_token, _aad(cred, "refresh_token"))
    cred.refresh_token_ct, cred.refresh_token_nonce, cred.key_id = (
        refresh.ct,
        refresh.nonce,
        refresh.kid,
    )
    cred.access_token_ct = cred.access_token_nonce = cred.access_token_expires_at = None
    if access_token and access_expires_at:
        access = ring.encrypt(access_token, _aad(cred, "access_token"))
        cred.access_token_ct, cred.access_token_nonce = access.ct, access.nonce
        cred.access_token_expires_at = access_expires_at


def read_refresh_token(cred: OAuthCredential) -> str:
    return get_keyring().decrypt(
        cred.refresh_token_ct, cred.refresh_token_nonce, cred.key_id, _aad(cred, "refresh_token")
    )


def read_access_token(cred: OAuthCredential) -> str | None:
    """The cached access token while it has more than a minute left."""
    if not (cred.access_token_ct and cred.access_token_nonce and cred.access_token_expires_at):
        return None
    if cred.access_token_expires_at <= utc_now():
        return None
    return get_keyring().decrypt(
        cred.access_token_ct, cred.access_token_nonce, cred.key_id, _aad(cred, "access_token")
    )


def reencrypt(cred: OAuthCredential) -> None:
    """Re-encrypt with the active key (key rotation)."""
    access = read_access_token(cred)
    store_tokens(cred, read_refresh_token(cred), access, cred.access_token_expires_at)


def _expires_at(tokens: dict[str, Any]) -> datetime:
    return utc_now() + timedelta(seconds=int(tokens.get("expires_in", 3600))) - EXPIRY_MARGIN


async def save_calendar_credential(
    user_id: UUID,
    tokens: dict[str, Any],
    scopes: set[str],
    *,
    ip: str | None,
    user_agent: str | None,
) -> bool:
    """Store the tokens from a calendar consent and emit CalendarConnected.

    Google returns a refresh token only with prompt=consent. Without one, an active credential
    keeps its refresh token; with no active credential the connect fails (returns False).
    """
    async with transaction() as db:
        cred = await calendar_credential(db, user_id)
        refresh_token = tokens.get("refresh_token")
        if not refresh_token:
            if cred is None or cred.status != CredentialStatus.active:
                return False
            refresh_token = read_refresh_token(cred)
        if cred is None:
            cred = OAuthCredential(
                id=new_id(),
                user_id=user_id,
                provider=Provider.google,
                purpose=CredentialPurpose.calendar,
            )
            db.add(cred)
        cred.scopes = sorted(scopes)
        cred.status = CredentialStatus.active
        cred.revoked_at = None
        store_tokens(cred, refresh_token, tokens.get("access_token"), _expires_at(tokens))
        db.add(AuditLog(user_id=user_id, kind="calendar_connected", ip=ip, user_agent=user_agent))
        event = new_event(
            CalendarConnected(scopes=cred.scopes), aggregate_id=cred.id, user_id=user_id
        )
        await emit(db, event)
    return True


async def google_access_token(user_id: UUID, *, force_refresh: bool = False) -> str:
    """A live access token for the calendar credential, refreshed on demand.

    Raises CalendarNotConnected without an active credential, and after Google answers
    `invalid_grant` (the credential then needs a reconnect). Other failures raise
    UpstreamUnavailable, which DBOS steps retry.
    """
    async with transaction() as db:
        cred = await calendar_credential(db, user_id)
        if cred is None or cred.status != CredentialStatus.active:
            raise CalendarNotConnected()
        cached = None if force_refresh else read_access_token(cred)
        if cached:
            return cached
        refresh_token = read_refresh_token(cred)
    try:
        tokens = await google.refresh_access_token(refresh_token)
    except GoogleError as e:
        if e.oauth_error != "invalid_grant":
            log.warning("google_refresh_failed", reason=str(e))
            raise UpstreamUnavailable() from None
        await _needs_reconnect(user_id)
        raise CalendarNotConnected() from None
    async with transaction() as db:
        cred = await calendar_credential(db, user_id)
        if cred is None or cred.status != CredentialStatus.active:  # disconnected meanwhile
            raise CalendarNotConnected()
        refresh_token = tokens.get("refresh_token") or refresh_token
        store_tokens(cred, refresh_token, tokens["access_token"], _expires_at(tokens))
    return tokens["access_token"]


async def _needs_reconnect(user_id: UUID) -> None:
    async with transaction() as db:
        cred = await calendar_credential(db, user_id)
        if cred is None or cred.status != CredentialStatus.active:
            return
        cred.status = CredentialStatus.needs_reconnect
        cred.access_token_ct = cred.access_token_nonce = cred.access_token_expires_at = None
        db.add(AuditLog(user_id=user_id, kind="calendar_needs_reconnect"))
        event = new_event(
            CalendarDisconnected(reason="invalid_grant"),
            aggregate_id=cred.id,
            user_id=user_id,
            actor=Actor.system,
        )
        await emit(db, event)


async def disconnect_calendar(user_id: UUID, *, ip: str | None, user_agent: str | None) -> None:
    """Revoke at Google, wipe the ciphertext, mark the credential revoked, emit the event."""
    async with transaction() as db:
        cred = await calendar_credential(db, user_id)
        if cred is None or cred.status == CredentialStatus.revoked:
            raise CalendarNotConnected()
        refresh_token = read_refresh_token(cred)
    try:
        await google.revoke(refresh_token)
    except GoogleError as e:
        log.warning("google_revoke_failed", reason=str(e))
        raise UpstreamUnavailable() from None
    async with transaction() as db:
        cred = await calendar_credential(db, user_id)
        if cred is None or cred.status == CredentialStatus.revoked:
            return
        cred.refresh_token_ct = cred.refresh_token_nonce = b""
        cred.access_token_ct = cred.access_token_nonce = cred.access_token_expires_at = None
        cred.status = CredentialStatus.revoked
        cred.revoked_at = utc_now()
        db.add(
            AuditLog(user_id=user_id, kind="calendar_disconnected", ip=ip, user_agent=user_agent)
        )
        event = new_event(
            CalendarDisconnected(reason="user"), aggregate_id=cred.id, user_id=user_id
        )
        await emit(db, event)
