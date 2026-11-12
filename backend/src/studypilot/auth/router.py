"""Sign-in, sign-out, CSRF token, current user and settings (API.md 3.1, AUTH_SECURITY.md 3)."""

from datetime import timedelta
from typing import Annotated, Any
from urllib.parse import urlencode

import structlog
from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.auth import google, sessions
from studypilot.auth.deps import DB, CurrentUser, client_meta
from studypilot.auth.google import GoogleError, random_token, sha256
from studypilot.auth.models import (
    AuditLog,
    CredentialPurpose,
    Identity,
    OAuthCredential,
    OAuthPurpose,
    OAuthState,
    Provider,
    User,
    UserSettings,
)
from studypilot.auth.schemas import (
    CalendarStatus,
    CsrfOut,
    Features,
    MeOut,
    SettingsOut,
    SettingsPatch,
    UserOut,
)
from studypilot.core.config import get_settings
from studypilot.core.errors import FieldError, UpstreamUnavailable, ValidationFailed
from studypilot.core.time import utc_now

log = structlog.get_logger("studypilot.auth")
router = APIRouter(tags=["auth"])
STATE_TTL = timedelta(minutes=10)


def safe_next(path: str) -> str | None:
    """`path` if it is a same-origin relative path. Browsers read `//host` and `/\\host` as
    another origin, so both are refused, as are control characters."""
    ok = path.startswith("/") and not path.startswith("//") and "\\" not in path
    return path if ok and path.isprintable() else None


def _to_login(error: str) -> RedirectResponse:
    response = RedirectResponse(f"/login?{urlencode({'error': error})}", status_code=302)
    sessions.clear_cookie(response, sessions.OAUTH_COOKIE)
    return response


@router.get("/auth/google/login", response_class=RedirectResponse, status_code=302)
async def google_login(db: DB, next: Annotated[str, Query()] = "/") -> RedirectResponse:
    next_path = safe_next(next)
    if next_path is None:
        raise ValidationFailed(errors=[FieldError(field="next", message="must be a relative path")])
    state, nonce, code_verifier, binding = (random_token() for _ in range(4))
    try:
        url = await google.authorize_url(state=state, nonce=nonce, code_verifier=code_verifier)
    except GoogleError as e:
        log.warning("google_unavailable", reason=str(e))
        raise UpstreamUnavailable() from None
    async with db.begin():
        db.add(
            OAuthState(
                state=state,
                purpose=OAuthPurpose.login,
                nonce=nonce,
                code_verifier=code_verifier,
                browser_binding_hash=sha256(binding),
                next_path=next_path,
                expires_at=utc_now() + STATE_TTL,
            )
        )
    response = RedirectResponse(url, status_code=302)
    sessions.set_cookie(response, sessions.OAUTH_COOKIE, binding, STATE_TTL)
    return response


async def _user_for(db: AsyncSession, claims: dict[str, Any]) -> User:
    """The user behind this Google subject, created on first sign-in. Never matched by email."""
    identity = await db.scalar(
        select(Identity).where(
            Identity.provider == Provider.google, Identity.subject == claims["sub"]
        )
    )
    if identity is None:
        # ponytail: a second Google account with an existing user's email fails on users.email;
        # handle it when V2 adds account linking.
        user = User(email=claims["email"], display_name=claims.get("name"))
        db.add(user)
        await db.flush()
        db.add(UserSettings(user_id=user.id))
        identity = Identity(user_id=user.id, provider=Provider.google, subject=claims["sub"])
        db.add(identity)
    else:
        user = await db.get_one(User, identity.user_id)
    identity.email = claims["email"]
    identity.email_verified = True
    identity.last_login_at = utc_now()
    return user


@router.get("/auth/google/callback", response_class=RedirectResponse, status_code=302)
async def google_callback(
    request: Request, db: DB, code: str = "", state: str = ""
) -> RedirectResponse:
    binding = request.cookies.get(sessions.OAUTH_COOKIE)
    try:
        if not (code and state and binding):
            raise GoogleError("missing code, state or binding cookie")
        async with db.begin():  # single use: claimed only if unused, unexpired and bound
            claimed = await db.execute(
                update(OAuthState)
                .where(
                    OAuthState.state == state,
                    OAuthState.purpose == OAuthPurpose.login,
                    OAuthState.used_at.is_(None),
                    OAuthState.expires_at > func.now(),
                    OAuthState.browser_binding_hash == sha256(binding),
                )
                .values(used_at=func.now())
                .returning(OAuthState.nonce, OAuthState.code_verifier, OAuthState.next_path)
            )
            row = claimed.one_or_none()
        if row is None:
            raise GoogleError("unknown, used, expired or unbound state")
        nonce, code_verifier, next_path = row
        tokens = await google.exchange_code(code, code_verifier)
        claims = await google.verify_id_token(str(tokens.get("id_token", "")), nonce)
    except GoogleError as e:
        log.warning("sign_in_failed", reason=str(e))
        return _to_login("failed")

    meta = client_meta(request)
    allowed = {e.lower() for e in get_settings().allowed_google_emails}
    async with db.begin():
        if claims["email"].lower() not in allowed:
            db.add(AuditLog(kind="sign_in_denied", data={"reason": "not_allowed"}, **meta))
            token = None
        else:
            user = await _user_for(db, claims)
            if old := request.cookies.get(sessions.SESSION_COOKIE):  # no session fixation
                await sessions.revoke_token(db, old, "replaced")
            token = sessions.create(db, user.id, **meta)
            db.add(AuditLog(user_id=user.id, kind="sign_in", **meta))
    if token is None:
        return _to_login("not_allowed")
    response = RedirectResponse(next_path, status_code=302)
    sessions.clear_cookie(response, sessions.OAUTH_COOKIE)
    sessions.set_cookie(response, sessions.SESSION_COOKIE, token, sessions.ABSOLUTE)
    return response


@router.post("/auth/logout", status_code=204)
async def logout(auth: CurrentUser, request: Request, db: DB) -> Response:
    async with db.begin():
        sessions.revoke(auth.session, "logout")
        db.add(AuditLog(user_id=auth.user.id, kind="sign_out", **client_meta(request)))
    response = Response(status_code=204)
    sessions.clear_cookie(response, sessions.SESSION_COOKIE)
    return response


@router.post("/auth/logout-all", status_code=204)
async def logout_all(auth: CurrentUser, request: Request, db: DB) -> Response:
    async with db.begin():
        await sessions.revoke_all(db, auth.user.id, "logout_all")
        db.add(
            AuditLog(
                user_id=auth.user.id, kind="sign_out", data={"all": True}, **client_meta(request)
            )
        )
    response = Response(status_code=204)
    sessions.clear_cookie(response, sessions.SESSION_COOKIE)
    return response


@router.get("/auth/csrf")
async def get_csrf_token(auth: CurrentUser) -> CsrfOut:
    return CsrfOut(csrf_token=sessions.csrf_token_for(auth.token))


@router.get("/me")
async def get_me(auth: CurrentUser, db: DB) -> MeOut:
    async with db.begin():
        credential = await db.scalar(
            select(OAuthCredential.status).where(
                OAuthCredential.user_id == auth.user.id,
                OAuthCredential.purpose == CredentialPurpose.calendar,
            )
        )
    user = auth.user
    return MeOut(
        user=UserOut(
            id=user.id, email=user.email, display_name=user.display_name, timezone=user.timezone
        ),
        # P0-06 adds the Study calendar and busy calendar IDs.
        calendar=CalendarStatus.model_validate({"status": credential or "not_connected"}),
        csrf_token=sessions.csrf_token_for(auth.token),
        features=Features(multi_user=get_settings().multi_user),
    )


def _settings_out(user: User, row: UserSettings) -> SettingsOut:
    return SettingsOut(
        timezone=user.timezone,
        quiet_hours=row.quiet_hours,
        max_daily_minutes=row.max_daily_minutes,
        session_minutes=row.session_minutes,
        reminder_minutes=row.reminder_minutes,
        style=row.style,
        desired_retention=row.desired_retention,
    )


@router.get("/settings")
async def read_settings(auth: CurrentUser, db: DB) -> SettingsOut:
    async with db.begin():
        row = await db.get_one(UserSettings, auth.user.id)
    return _settings_out(auth.user, row)


@router.patch("/settings")
async def update_settings(auth: CurrentUser, patch: SettingsPatch, db: DB) -> SettingsOut:
    changes = patch.model_dump(exclude_unset=True, exclude_none=True)  # null means unchanged
    async with db.begin():
        row = await db.get_one(UserSettings, auth.user.id)
        if "timezone" in changes:
            auth.user.timezone = changes.pop("timezone")
        for field in changes:
            setattr(row, field, getattr(patch, field))  # value objects stay models, not dicts
    return _settings_out(auth.user, row)
