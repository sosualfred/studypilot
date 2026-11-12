"""Google sign-in, sessions and CSRF against mocked Google endpoints (P0-05 acceptance)."""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from dbos import DBOS
from joserfc.jwk import RSAKey
from sqlalchemy import func, select, update

from studypilot.auth import sessions
from studypilot.auth.google import sha256
from studypilot.auth.models import AuditLog, Identity, OAuthState, UserSession
from studypilot.auth.sessions import OAUTH_COOKIE, SESSION_COOKIE
from studypilot.auth.workflows import purge_expired
from studypilot.core import ratelimit
from studypilot.core.db import transaction
from studypilot.core.time import utc_now
from studypilot.worker.__main__ import SCHEDULES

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


async def test_auth_calls_are_limited_per_ip(client: httpx.AsyncClient) -> None:
    for _ in range(10):
        assert (await client.get("/api/auth/csrf")).status_code == 401
    r = await client.get("/api/auth/csrf")
    assert (r.status_code, r.json()["code"]) == (429, "rate_limited")
    assert r.headers["content-type"] == "application/problem+json"
    assert 0 < int(r.headers["retry-after"]) <= 60
    assert (await client.get("/api/me")).status_code == 401  # only /api/auth/* is limited by IP


async def test_the_21st_denied_sign_in_in_an_hour_blocks_the_ip(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    for _ in range(20):
        ratelimit.sign_in_denied("127.0.0.1")  # the ASGI test client's address
    r = await finish_login(
        client, fake_google, await start_login(client), email="stranger@example.test"
    )
    assert r.headers["location"] == "/login?error=not_allowed"
    r = await client.get("/api/auth/google/login")
    assert (r.status_code, r.json()["code"]) == (429, "rate_limited")
    assert int(r.headers["retry-after"]) > 60  # the 15-minute block, not the per-minute limit


@pytest.mark.usefixtures("dbos_worker")
async def test_the_hourly_purge_deletes_only_expired_sessions_and_states(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    await sign_in(client, fake_google)
    old_state = (await start_login(client))["state"]
    live_state = (await start_login(client))["state"]
    past = utc_now() - timedelta(seconds=1)
    async with transaction() as db:
        user_id = await db.scalar(
            select(Identity.user_id).where(Identity.subject == fake_google.sub)
        )
        assert user_id is not None
        idle, absolute = (sessions.create(db, user_id, ip=None, user_agent=None) for _ in "ab")
        await db.flush()
        for token, column in [(idle, "idle_expires_at"), (absolute, "absolute_expires_at")]:
            await db.execute(
                update(UserSession)
                .where(UserSession.token_hash == sha256(token))
                .values({column: past})
            )
        await db.execute(
            update(OAuthState).where(OAuthState.state == old_state).values(expires_at=past)
        )

    await purge_expired(utc_now(), None)
    async with transaction() as db:
        left = set(await db.scalars(select(UserSession.token_hash)))
        states = set(
            await db.scalars(
                select(OAuthState.state).where(OAuthState.state.in_([old_state, live_state]))
            )
        )
    assert not {sha256(idle), sha256(absolute)} & left
    assert states == {live_state}
    assert (await client.get("/api/me")).status_code == 200  # the live session survives

    await DBOS.apply_schedules_async(SCHEDULES)  # what the worker does at start
    assert DBOS.get_schedule("auth.purge_expired") is not None
    DBOS.delete_schedule("auth.purge_expired")  # it must not fire during the test run
