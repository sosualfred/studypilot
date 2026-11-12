"""Google OIDC sign-in (AUTH_SECURITY.md 3): discovery, authorize URL, code exchange, ID token."""

import base64
import hashlib
import secrets
from typing import Any, cast
from urllib.parse import urlencode

import httpx
from joserfc import jwt
from joserfc.errors import InvalidKeyIdError, JoseError
from joserfc.jwk import KeySet

from studypilot.core.config import get_settings

DISCOVERY_URL = "https://accounts.google.com/.well-known/openid-configuration"
ISSUERS = ["https://accounts.google.com", "accounts.google.com"]
LEEWAY_SECONDS = 60


class GoogleError(Exception):
    """Sign-in failed. The message is for logs only; redirects say `error=failed`."""


def random_token() -> str:
    """32 random bytes, base64url without padding."""
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode()


def sha256(value: str) -> bytes:
    return hashlib.sha256(value.encode()).digest()


def pkce_challenge(code_verifier: str) -> str:
    return base64.urlsafe_b64encode(sha256(code_verifier)).rstrip(b"=").decode()


def redirect_uri() -> str:
    return f"{get_settings().base_url.rstrip('/')}/api/auth/google/callback"


async def _request(method: str, url: str, **kwargs: Any) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.request(method, url, **kwargs)
            response.raise_for_status()
            return response.json()
    except httpx.HTTPStatusError as e:  # never the body: it can echo the code
        raise GoogleError(f"{method} {url} returned {e.response.status_code}") from None
    except (httpx.HTTPError, ValueError) as e:
        raise GoogleError(f"{method} {url} failed: {type(e).__name__}") from None


# ponytail: cached for the process lifetime; Google's endpoints are stable, and keys refetch on
# an unknown kid. Add a TTL if that ever falls short.
_discovery: dict[str, Any] | None = None
_keys: KeySet | None = None


async def discovery() -> dict[str, Any]:
    global _discovery
    if _discovery is None:
        _discovery = await _request("GET", DISCOVERY_URL)
    return _discovery


async def _key_set(*, refresh: bool = False) -> KeySet:
    global _keys
    if _keys is None or refresh:
        jwks = await _request("GET", (await discovery())["jwks_uri"])
        _keys = KeySet.import_key_set(cast(Any, jwks))  # joserfc validates the shape
    return _keys


async def authorize_url(*, state: str, nonce: str, code_verifier: str) -> str:
    params = {
        "response_type": "code",
        "client_id": get_settings().google_oauth_client_id,
        "redirect_uri": redirect_uri(),
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": pkce_challenge(code_verifier),
        "code_challenge_method": "S256",
        "access_type": "online",
        "prompt": "select_account",
    }
    return f"{(await discovery())['authorization_endpoint']}?{urlencode(params)}"


async def exchange_code(code: str, code_verifier: str) -> dict[str, Any]:
    settings = get_settings()
    return await _request(
        "POST",
        (await discovery())["token_endpoint"],
        data={
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": code_verifier,
            "client_id": settings.google_oauth_client_id,
            "client_secret": settings.google_oauth_client_secret.get_secret_value(),
            "redirect_uri": redirect_uri(),
        },
    )


async def verify_id_token(id_token: str, nonce: str) -> dict[str, Any]:
    """Check signature (JWKS), iss, aud, exp and iat (60 s leeway), nonce and email_verified."""
    try:
        try:
            token = jwt.decode(id_token, await _key_set(), algorithms=["RS256"])
        except InvalidKeyIdError:  # Google rotated its keys
            token = jwt.decode(id_token, await _key_set(refresh=True), algorithms=["RS256"])
        jwt.JWTClaimsRegistry(
            leeway=LEEWAY_SECONDS,
            iss={"essential": True, "values": ISSUERS},
            sub={"essential": True},
            exp={"essential": True},
            iat={"essential": True},
        ).validate(token.claims)
    except JoseError as e:
        raise GoogleError(f"id token rejected: {type(e).__name__}") from None
    claims = token.claims
    if claims.get("aud") != get_settings().google_oauth_client_id:
        raise GoogleError("id token rejected: wrong audience")
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise GoogleError("id token rejected: nonce mismatch")
    if claims.get("email_verified") is not True or not claims.get("email"):
        raise GoogleError("id token rejected: email not verified")
    return claims
