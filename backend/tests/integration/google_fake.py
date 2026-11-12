"""A fake Google (discovery, JWKS, token and revoke endpoints) and sign-in helpers.

The `fake_google` and `client` fixtures live in conftest.py.
"""

import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import respx
from joserfc import jwt
from joserfc.jwk import RSAKey

from studypilot.api.app import create_app
from studypilot.auth import google
from studypilot.auth.sessions import OAUTH_COOKIE
from studypilot.calendar import google_client

from .events_harness import drain

BASE = "https://testserver"
CLIENT_ID = "test-client.apps.googleusercontent.com"
TOKEN_URL = "https://oauth2.example.test/token"
JWKS_URL = "https://oauth2.example.test/certs"
REVOKE_URL = "https://oauth2.example.test/revoke"
DISCOVERY = {
    "authorization_endpoint": "https://accounts.example.test/auth",
    "token_endpoint": TOKEN_URL,
    "jwks_uri": JWKS_URL,
    "revocation_endpoint": REVOKE_URL,
}


@dataclass
class FakeGoogle:
    mock: respx.MockRouter  # add more routes (Calendar API) to it
    key: RSAKey
    email: str
    sub: str
    token_route: respx.Route
    revoke_route: respx.Route
    other_email: str  # also allowlisted, for a second user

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


def new_client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=create_app())
    return httpx.AsyncClient(transport=transport, base_url=BASE, headers={"origin": BASE})


async def start(client: httpx.AsyncClient, path: str, **query: str) -> dict[str, str]:
    """Follow our redirect to Google; returns the authorize URL's query parameters."""
    r = await client.get(path, params=query)
    assert r.status_code == 302, r.text
    assert OAUTH_COOKIE in client.cookies
    return {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}


async def start_login(client: httpx.AsyncClient, next_path: str = "/capture") -> dict[str, str]:
    return await start(client, "/api/auth/google/login", next=next_path)


async def finish_login(
    client: httpx.AsyncClient,
    fake: FakeGoogle,
    params: dict[str, str],
    callback: str = "/api/auth/google/callback",
    *,
    tokens: dict[str, Any] | None = None,
    **id_claims: Any,
) -> httpx.Response:
    """Return from Google to `callback`. The token endpoint checks PKCE and answers with an
    ID token (overridden by `id_claims`) plus `tokens`."""

    def token_endpoint(request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        assert google.pkce_challenge(form["code_verifier"]) == params["code_challenge"]
        assert (form["code"], form["client_secret"]) == ("auth-code", "test-secret")
        id_token = fake.id_token(**{"nonce": params["nonce"], **id_claims})
        return httpx.Response(200, json={"id_token": id_token, **(tokens or {})})

    fake.token_route.side_effect = token_endpoint
    return await client.get(callback, params={"code": "auth-code", "state": params["state"]})


async def sign_in(client: httpx.AsyncClient, fake: FakeGoogle) -> str:
    """Sign in and return the CSRF token."""
    r = await finish_login(client, fake, await start_login(client))
    assert r.headers["location"] == "/capture"
    return (await client.get("/api/auth/csrf")).json()["csrf_token"]


async def sign_in_other(client: httpx.AsyncClient, fake: FakeGoogle) -> str:
    """Sign in as a second allowlisted user; returns the CSRF token."""
    params = await start_login(client)
    r = await finish_login(client, fake, params, email=fake.other_email, sub=f"other-{fake.sub}")
    assert r.headers["location"] == "/capture"
    return (await client.get("/api/auth/csrf")).json()["csrf_token"]


# Calendar consent (P0-06)
CALENDAR_API = google_client.API
STUDY_ID = "study-1@group.calendar.google.com"
GRANTED = " ".join(("openid", "email", *google.CALENDAR_SCOPES))
TOKENS = {
    "access_token": "ya29.access-secret",
    "refresh_token": "1//refresh-secret",
    "expires_in": 3599,
    "scope": GRANTED,
    "token_type": "Bearer",
}


async def connect(client: httpx.AsyncClient, fake: FakeGoogle, **tokens: object) -> httpx.Response:
    """Consent with `tokens`, then drain, so no test leaves events for the next one."""
    params = await start(client, "/api/calendar/connect")
    r = await finish_login(
        client, fake, params, "/api/calendar/callback", tokens={**TOKENS, **tokens}
    )
    await drain()
    return r
