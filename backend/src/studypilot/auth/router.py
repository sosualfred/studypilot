"""Sign-in, sign-out, calendar consent, CSRF token, current user and settings
(API.md 3.1 and 3.2, AUTH_SECURITY.md 3 and 4)."""

from datetime import timedelta
from typing import Annotated, Any
from urllib.parse import urlencode
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.auth import google, service, sessions
from studypilot.auth.deps import DB, CurrentUser, client_meta
from studypilot.auth.google import GoogleError, random_token, sha256
from studypilot.auth.models import (
    AuditLog,
    CredentialStatus,
    Identity,
    OAuthPurpose,
    OAuthState,
    Provider,
    User,
    UserSettings,
)
from studypilot.auth.schemas import (
    CsrfOut,
    Features,
    MeOut,
    SettingsOut,
    SettingsPatch,
    UserOut,
)
from studypilot.calendar import service as calendar_service
from studypilot.core import ratelimit
from studypilot.core.config import get_settings
from studypilot.core.errors import FieldError, UpstreamUnavailable, ValidationFailed
from studypilot.core.time import utc_now

log = structlog.get_logger("studypilot.auth")


def _ip(request: Request) -> str:
    return client_meta(request)["ip"] or "unknown"


async def _limit_auth_calls(request: Request) -> None:
    """/api/auth/* is limited per IP, and a blocked IP is refused (AUTH_SECURITY.md 10)."""
    if request.url.path.startswith("/api/auth/"):
        ratelimit.auth_call(_ip(request))


router = APIRouter(tags=["auth"], dependencies=[Depends(_limit_auth_calls)])
STATE_TTL = timedelta(minutes=10)
LOGIN_CALLBACK = "/api/auth/google/callback"
CALENDAR_CALLBACK = "/api/calendar/callback"


def safe_next(path: str) -> str | None:
    """`path` if it is a same-origin relative path. Browsers read `//host` and `/\\host` as
    another origin, so both are refused, as are control characters."""
    ok = path.startswith("/") and not path.startswith("//") and "\\" not in path
    return path if ok and path.isprintable() else None


def _new_state(
    purpose: OAuthPurpose, *, next_path: str, user_id: UUID | None = None
) -> tuple[OAuthState, str]:
    """A handshake row (state, nonce, PKCE verifier) and the binding value for its cookie."""
    binding = random_token()
    handshake = OAuthState(
        state=random_token(),
        purpose=purpose,
        nonce=random_token(),
        code_verifier=random_token(),
        browser_binding_hash=sha256(binding),
        user_id=user_id,
        next_path=next_path,
        expires_at=utc_now() + STATE_TTL,
    )
    return handshake, binding


async def _start(
    db: AsyncSession, handshake: OAuthState, binding: str, params: dict[str, str], callback: str
) -> RedirectResponse:
    """Store the handshake and redirect to Google with the binding cookie set."""
    try:
        url = await google.authorize_url(
            params,
            state=handshake.state,
            nonce=handshake.nonce,
            code_verifier=handshake.code_verifier,
            callback=callback,
        )
    except GoogleError as e:
        log.warning("google_unavailable", reason=str(e))
        raise UpstreamUnavailable() from None
    async with db.begin():
        db.add(handshake)
    response = RedirectResponse(url, status_code=302)
    sessions.set_cookie(response, sessions.OAUTH_COOKIE, binding, STATE_TTL)
    return response


async def _claim_state(
    db: AsyncSession,
    request: Request,
    state: str,
    purpose: OAuthPurpose,
    user_id: UUID | None = None,
) -> tuple[str, str, str]:
    """Mark the handshake used and return (nonce, code_verifier, next_path). Single use: only an
    unused, unexpired handshake of this purpose, bound to this browser, is claimed."""
    binding = request.cookies.get(sessions.OAUTH_COOKIE)
    if not (state and binding):
        raise GoogleError("missing state or binding cookie")
    conditions = [
        OAuthState.state == state,
        OAuthState.purpose == purpose,
        OAuthState.used_at.is_(None),
        OAuthState.expires_at > func.now(),
        OAuthState.browser_binding_hash == sha256(binding),
    ]
    if user_id is not None:
        conditions.append(OAuthState.user_id == user_id)
    async with db.begin():
        claimed = await db.execute(
            update(OAuthState)
            .where(*conditions)
            .values(used_at=func.now())
            .returning(OAuthState.nonce, OAuthState.code_verifier, OAuthState.next_path)
        )
        row = claimed.one_or_none()
    if row is None:
        raise GoogleError("unknown, used, expired or unbound state")
    nonce, code_verifier, next_path = row
    return nonce, code_verifier, next_path


def _redirect(path: str, **query: str) -> RedirectResponse:
    response = RedirectResponse(f"{path}?{urlencode(query)}", status_code=302)
    sessions.clear_cookie(response, sessions.OAUTH_COOKIE)
    return response


@router.get("/auth/google/login", response_class=RedirectResponse, status_code=302)
async def google_login(db: DB, next: Annotated[str, Query()] = "/") -> RedirectResponse:
    next_path = safe_next(next)
    if next_path is None:
        raise ValidationFailed(errors=[FieldError(field="next", message="must be a relative path")])
    handshake, binding = _new_state(OAuthPurpose.login, next_path=next_path)
    return await _start(db, handshake, binding, google.LOGIN_PARAMS, LOGIN_CALLBACK)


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
    try:
        if not code:
            raise GoogleError("missing code")
        nonce, code_verifier, next_path = await _claim_state(db, request, state, OAuthPurpose.login)
        tokens = await google.exchange_code(code, code_verifier, LOGIN_CALLBACK)
        claims = await google.verify_id_token(str(tokens.get("id_token", "")), nonce)
    except GoogleError as e:
        log.warning("sign_in_failed", reason=str(e))
        ratelimit.sign_in_denied(_ip(request))
        return _redirect("/login", error="failed")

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
        ratelimit.sign_in_denied(_ip(request))
        return _redirect("/login", error="not_allowed")
    response = RedirectResponse(next_path, status_code=302)
    sessions.clear_cookie(response, sessions.OAUTH_COOKIE)
    sessions.set_cookie(response, sessions.SESSION_COOKIE, token, sessions.ABSOLUTE)
    return response


@router.get("/calendar/connect", response_class=RedirectResponse, status_code=302)
async def calendar_connect(auth: CurrentUser, db: DB) -> RedirectResponse:
    """Incremental consent for the calendar scopes (AUTH_SECURITY.md 4)."""
    async with db.begin():
        current = await service.calendar_status(db, auth.user.id)
    params = {
        "scope": " ".join(("openid", "email", *google.CALENDAR_SCOPES)),
        "access_type": "offline",
        "include_granted_scopes": "true",
        "login_hint": auth.user.email,
    }
    if current != CredentialStatus.active:
        # Only then: Google keeps at most 100 refresh tokens per account and client.
        params["prompt"] = "consent"
    handshake, binding = _new_state(
        OAuthPurpose.calendar, next_path="/settings", user_id=auth.user.id
    )
    return await _start(db, handshake, binding, params, CALENDAR_CALLBACK)


@router.get("/calendar/callback", response_class=RedirectResponse, status_code=302)
async def calendar_callback(
    auth: CurrentUser, request: Request, db: DB, code: str = "", state: str = ""
) -> RedirectResponse:
    try:
        if not code:
            raise GoogleError("missing code")
        nonce, code_verifier, _ = await _claim_state(
            db, request, state, OAuthPurpose.calendar, auth.user.id
        )
        tokens = await google.exchange_code(code, code_verifier, CALENDAR_CALLBACK)
        claims = await google.verify_id_token(str(tokens.get("id_token", "")), nonce)
        async with db.begin():
            same_account = await db.scalar(
                select(Identity.id).where(
                    Identity.user_id == auth.user.id,
                    Identity.provider == Provider.google,
                    Identity.subject == claims["sub"],
                )
            )
        if same_account is None:
            raise GoogleError("calendar consent came from another Google account")
    except GoogleError as e:
        log.warning("calendar_connect_failed", reason=str(e))
        return _redirect("/settings", calendar="failed")
    scopes = set(str(tokens.get("scope", "")).split())
    if not scopes.issuperset(google.CALENDAR_SCOPES):
        return _redirect("/settings", calendar="missing_scopes")
    if not await service.save_calendar_credential(
        auth.user.id, tokens, scopes, **client_meta(request)
    ):
        log.warning("calendar_connect_failed", reason="no refresh token")
        return _redirect("/settings", calendar="failed")
    return _redirect("/settings", calendar="connected")


@router.post("/calendar/disconnect", status_code=204)
async def calendar_disconnect(auth: CurrentUser, request: Request) -> Response:
    await service.disconnect_calendar(auth.user.id, **client_meta(request))
    return Response(status_code=204)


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
        calendar = await calendar_service.status(db, auth.user.id)
    user = auth.user
    return MeOut(
        user=UserOut(
            id=user.id, email=user.email, display_name=user.display_name, timezone=user.timezone
        ),
        calendar=calendar,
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
