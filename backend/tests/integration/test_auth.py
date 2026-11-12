"""Google sign-in, sessions and CSRF against mocked Google endpoints (P0-05 acceptance)."""

import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx
from joserfc import jwt
from joserfc.jwk import RSAKey
from sqlalchemy import func, select, update

from studypilot.api.app import create_app
from studypilot.auth import google
from studypilot.auth.models import AuditLog, Identity, UserSession
from studypilot.auth.sessions import OAUTH_COOKIE, SESSION_COOKIE
from studypilot.core import config
from studypilot.core.db import transaction
from studypilot.core.ids import new_id
from studypilot.core.time import utc_now

BASE = "https://testserver"
CLIENT_ID = "test-client.apps.googleusercontent.com"
TOKEN_URL = "https://oauth2.example.test/token"
JWKS_URL = "https://oauth2.example.test/certs"


@dataclass
class FakeGoogle:
    key: RSAKey
    email: str
    sub: str
    token_route: respx.Route

    def id_token(
        self, nonce: str, *, key: RSAKey | None = None, exp_in: int = 3600, **claims: Any
    ) -> str:
        now = int(time.time())
        payload = {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": self.sub,
            "email": self.email,
            "email_verified": True,
            "name": "Test Student",
            "iat": now,
            "exp": now + exp_in,
            "nonce": nonce,
            **claims,
        }
        return jwt.encode({"alg": "RS256", "kid": "k1"}, payload, key or self.key)


@pytest.fixture
def fake_google(database_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGoogle]:
    email, sub = f"{new_id().hex}@example.test", new_id().hex
    monkeypatch.setenv("SP_BASE_URL", BASE)
    monkeypatch.setenv("SP_ALLOWED_GOOGLE_EMAILS", f"other@example.test, {email.upper()}")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "test-secret")
    monkeypatch.setattr(google, "_discovery", None)
    monkeypatch.setattr(google, "_keys", None)
    config.get_settings.cache_clear()
    key = RSAKey.generate_key(2048, parameters={"kid": "k1"})
    with respx.mock(assert_all_called=False) as mock:
        mock.get(google.DISCOVERY_URL).respond(
            json={
                "authorization_endpoint": "https://accounts.example.test/auth",
                "token_endpoint": TOKEN_URL,
                "jwks_uri": JWKS_URL,
            }
        )
        mock.get(JWKS_URL).respond(json={"keys": [key.as_dict(private=False)]})
        yield FakeGoogle(key, email, sub, mock.post(TOKEN_URL))
    config.get_settings.cache_clear()


@pytest.fixture
async def client(fake_google: FakeGoogle) -> AsyncIterator[httpx.AsyncClient]:
    async with new_client() as c:
        yield c


def new_client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=create_app())
    return httpx.AsyncClient(transport=transport, base_url=BASE, headers={"origin": BASE})


async def start_login(client: httpx.AsyncClient, next_path: str = "/capture") -> dict[str, str]:
    r = await client.get("/api/auth/google/login", params={"next": next_path})
    assert r.status_code == 302, r.text
    assert OAUTH_COOKIE in client.cookies
    return {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}


async def finish_login(
    client: httpx.AsyncClient, fake: FakeGoogle, params: dict[str, str], **token_args: Any
) -> httpx.Response:
    def token_endpoint(request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        assert google.pkce_challenge(form["code_verifier"]) == params["code_challenge"]
        assert (form["code"], form["client_secret"]) == ("auth-code", "test-secret")
        return httpx.Response(
            200, json={"id_token": fake.id_token(**{"nonce": params["nonce"], **token_args})}
        )

    fake.token_route.side_effect = token_endpoint
    return await client.get(
        "/api/auth/google/callback", params={"code": "auth-code", "state": params["state"]}
    )


async def sign_in(client: httpx.AsyncClient, fake: FakeGoogle) -> str:
    r = await finish_login(client, fake, await start_login(client))
    assert r.headers["location"] == "/capture"
    return (await client.get("/api/auth/csrf")).json()["csrf_token"]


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
