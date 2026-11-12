"""Google sign-in, sessions and CSRF against mocked Google endpoints (P0-05 acceptance)."""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from joserfc.jwk import RSAKey
from sqlalchemy import func, select, update

from studypilot.auth.models import AuditLog, Identity, UserSession
from studypilot.auth.sessions import OAUTH_COOKIE, SESSION_COOKIE
from studypilot.core.db import transaction
from studypilot.core.time import utc_now

from .google_fake import BASE, FakeGoogle, finish_login, new_client, sign_in, start_login


async def test_valid_login_creates_user_identity_and_session(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    params = await start_login(client, "/capture?course=1")
    assert params["code_challenge_method"] == "S256"
    assert (params["scope"], params["prompt"]) == ("openid email profile", "select_account")
    r = await finish_login(client, fake_google, params)
    assert (r.status_code, r.headers["location"]) == (302, "/capture?course=1")
    assert SESSION_COOKIE in client.cookies
    assert OAUTH_COOKIE not in client.cookies
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "Secure" in cookie
    assert "SameSite=lax" in cookie

    me = (await client.get("/api/me")).json()
    assert me["user"]["email"] == fake_google.email
    assert me["calendar"] == {
        "status": "not_connected",
        "study_calendar_id": None,
        "busy_calendar_ids": [],
        "last_synced_at": None,
    }
    assert me["csrf_token"] == (await client.get("/api/auth/csrf")).json()["csrf_token"]
    async with transaction() as db:
        identity = await db.scalar(select(Identity).where(Identity.subject == fake_google.sub))
        assert identity is not None
        assert identity.email_verified
        live = select(func.count()).where(
            UserSession.user_id == identity.user_id, UserSession.revoked_at.is_(None)
        )
        assert await db.scalar(live) == 1


@pytest.mark.parametrize(
    "token_args",
    [
        {"nonce": "not-the-nonce"},
        {"aud": "someone-else.apps.googleusercontent.com"},
        {"exp_in": -120},  # beyond the 60-second leeway
        {"email_verified": False},
        {"iss": "https://accounts.example.test"},
        {"key": RSAKey.generate_key(2048, parameters={"kid": "k1"})},  # bad signature
    ],
    ids=["nonce", "audience", "expired", "unverified_email", "issuer", "signature"],
)
async def test_bad_id_tokens_are_rejected(
    client: httpx.AsyncClient, fake_google: FakeGoogle, token_args: dict[str, Any]
) -> None:
    r = await finish_login(client, fake_google, await start_login(client), **token_args)
    assert r.headers["location"] == "/login?error=failed"
    assert SESSION_COOKIE not in client.cookies


async def test_wrong_state_or_missing_binding_cookie_is_rejected(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    params = await start_login(client)
    r = await finish_login(client, fake_google, {**params, "state": "not-the-state"})
    assert r.headers["location"] == "/login?error=failed"

    params = await start_login(client)
    client.cookies.delete(OAUTH_COOKIE)
    r = await finish_login(client, fake_google, params)
    assert r.headers["location"] == "/login?error=failed"

    params = await start_login(client)
    client.cookies.set(OAUTH_COOKIE, "another-browser")
    r = await finish_login(client, fake_google, params)
    assert r.headers["location"] == "/login?error=failed"
    assert SESSION_COOKIE not in client.cookies


async def test_email_off_the_allowlist_is_denied_and_audited(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    denied = select(func.count()).where(AuditLog.kind == "sign_in_denied")
    async with transaction() as db:
        before = await db.scalar(denied)
    r = await finish_login(
        client, fake_google, await start_login(client), email="stranger@example.test"
    )
    assert r.headers["location"] == "/login?error=not_allowed"
    assert SESSION_COOKIE not in client.cookies
    async with transaction() as db:
        assert await db.scalar(denied) == (before or 0) + 1


@pytest.mark.parametrize("next_path", ["//evil.com", "/\\evil.com", "https://evil.com", "capture"])
async def test_login_refuses_next_outside_the_app(
    client: httpx.AsyncClient, next_path: str
) -> None:
    r = await client.get("/api/auth/google/login", params={"next": next_path})
    assert (r.status_code, r.json()["code"]) == (422, "validation_error")


async def test_unsafe_requests_need_the_csrf_token_and_origin(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    csrf = await sign_in(client, fake_google)
    for headers in (
        {},
        {"x-csrf-token": "wrong"},
        {"x-csrf-token": csrf, "origin": "https://evil.example"},
        {"x-csrf-token": csrf, "origin": ""},  # no Origin and no Referer
    ):
        r = await client.post("/api/auth/logout", headers=headers)
        assert (r.status_code, r.json()["code"]) == (403, "csrf_failed"), headers
    referer_only = {"x-csrf-token": csrf, "origin": "", "referer": f"{BASE}/settings"}
    assert (await client.post("/api/auth/logout", headers=referer_only)).status_code == 204
    r = await client.get("/api/me")
    assert (r.status_code, r.json()["code"]) == (401, "unauthenticated")


async def test_logout_all_revokes_every_session(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    csrf = await sign_in(client, fake_google)
    async with new_client() as other:
        await sign_in(other, fake_google)
        r = await client.post("/api/auth/logout-all", headers={"x-csrf-token": csrf})
        assert r.status_code == 204
        assert (await other.get("/api/me")).status_code == 401
    assert (await client.get("/api/me")).status_code == 401


async def test_signing_in_again_replaces_the_old_session(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    await sign_in(client, fake_google)
    old = client.cookies[SESSION_COOKIE]
    await sign_in(client, fake_google)
    assert client.cookies[SESSION_COOKIE] != old
    async with new_client() as replay:
        replay.cookies.set(SESSION_COOKIE, old)
        assert (await replay.get("/api/me")).status_code == 401


@pytest.mark.parametrize("column", ["idle_expires_at", "absolute_expires_at"])
async def test_expired_sessions_get_401(
    client: httpx.AsyncClient, fake_google: FakeGoogle, column: str
) -> None:
    await sign_in(client, fake_google)
    async with transaction() as db:
        identity = await db.scalar(select(Identity).where(Identity.subject == fake_google.sub))
        assert identity is not None
        await db.execute(
            update(UserSession)
            .where(UserSession.user_id == identity.user_id)
            .values({column: utc_now() - timedelta(seconds=1)})
        )
    r = await client.get("/api/me")
    assert (r.status_code, r.json()["code"]) == (401, "unauthenticated")


async def test_settings_read_and_partial_update(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    settings = (await client.get("/api/settings")).json()
    assert settings["timezone"] == "America/Toronto"
    assert settings["session_minutes"] == 45
    assert settings["desired_retention"] == "0.90"

    r = await client.patch(
        "/api/settings", json={"timezone": "Europe/Paris", "session_minutes": 30}, headers=csrf
    )
    assert r.status_code == 200, r.text
    assert (r.json()["timezone"], r.json()["session_minutes"], r.json()["max_daily_minutes"]) == (
        "Europe/Paris",
        30,
        180,
    )
    assert (await client.get("/api/settings")).json() == r.json()
    for bad in ({"timezone": "Mars/Olympus"}, {"session_minutes": 60}, {"unknown": 1}):
        r = await client.patch("/api/settings", json=bad, headers=csrf)
        assert r.status_code == 422, bad
