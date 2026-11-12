"""Calendar connect, Study calendar, token refresh, disconnect and key rotation (P0-06)."""

import base64
import json
import os
import secrets
from datetime import timedelta
from urllib.parse import parse_qs, quote
from uuid import UUID

import httpx
import pytest
import respx
from sqlalchemy import select, text, update

from studypilot.auth import google
from studypilot.auth import service as auth_service
from studypilot.auth.models import CredentialStatus, Identity, OAuthCredential
from studypilot.calendar import google_client
from studypilot.calendar.models import CalendarLink
from studypilot.core import config, crypto
from studypilot.core.db import transaction
from studypilot.core.errors import CalendarNotConnected
from studypilot.core.time import utc_now
from studypilot.worker.rotate_keys import rotate

from .events_harness import assert_emitted, drain
from .google_fake import FakeGoogle, finish_login, sign_in, start

pytestmark = pytest.mark.usefixtures("dbos_worker")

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


async def user_id(fake: FakeGoogle) -> UUID:
    async with transaction() as db:
        found = await db.scalar(select(Identity.user_id).where(Identity.subject == fake.sub))
    assert found is not None
    return found


async def credential(fake: FakeGoogle) -> OAuthCredential:
    async with transaction() as db:
        cred = await auth_service.calendar_credential(db, await user_id(fake))
    assert cred is not None
    return cred


async def expire_access_token(fake: FakeGoogle) -> None:
    async with transaction() as db:
        await db.execute(
            update(OAuthCredential)
            .where(OAuthCredential.user_id == await user_id(fake))
            .values(access_token_expires_at=utc_now() - timedelta(minutes=1))
        )


@pytest.fixture(autouse=True)
def calendar_api(fake_google: FakeGoogle) -> tuple[respx.Route, respx.Route]:
    """Routes for calendars.insert and calendars.get of the Study calendar."""
    created = fake_google.mock.post(f"{CALENDAR_API}/calendars").respond(json={"id": STUDY_ID})
    fetched = fake_google.mock.get(f"{CALENDAR_API}/calendars/{quote(STUDY_ID, safe='')}")
    return created, fetched.respond(json={"id": STUDY_ID})


async def test_connect_encrypts_tokens_and_creates_one_study_calendar(
    client: httpx.AsyncClient,
    fake_google: FakeGoogle,
    calendar_api: tuple[respx.Route, respx.Route],
) -> None:
    created, fetched = calendar_api
    await sign_in(client, fake_google)
    params = await start(client, "/api/calendar/connect")
    assert set(params["scope"].split()) == set(GRANTED.split())
    assert params["access_type"] == "offline"
    assert (params["include_granted_scopes"], params["prompt"]) == ("true", "consent")
    assert params["login_hint"] == fake_google.email
    r = await finish_login(client, fake_google, params, "/api/calendar/callback", tokens=TOKENS)
    assert r.headers["location"] == "/settings?calendar=connected"

    async with transaction() as db:  # no plaintext token anywhere in the row
        row = (
            await db.execute(
                text(
                    "SELECT refresh_token_ct, access_token_ct, row_to_json(c)::text AS whole"
                    " FROM oauth_credentials c WHERE user_id = :u"
                ),
                {"u": await user_id(fake_google)},
            )
        ).one()
    assert b"refresh-secret" not in row.refresh_token_ct
    assert b"access-secret" not in row.access_token_ct
    assert "secret" not in row.whole
    await assert_emitted("CalendarConnected", scopes=list(google.CALENDAR_SCOPES))

    await drain()
    assert created.call_count == 1
    request = created.calls.last.request
    assert request.headers["authorization"] == "Bearer ya29.access-secret"
    assert json.loads(request.content) == {
        "summary": "Study (StudyPilot)",
        "description": "Managed by StudyPilot",
        "timeZone": "America/Toronto",
    }
    async with transaction() as db:
        link = await db.get(CalendarLink, await user_id(fake_google))
    assert link is not None
    assert link.study_calendar_id == STUDY_ID

    # A second consent keeps the refresh token and the calendar.
    r = await connect(client, fake_google, refresh_token=None)
    assert r.headers["location"] == "/settings?calendar=connected"
    await drain()
    assert created.call_count == 1
    assert fetched.call_count == 1
    me = (await client.get("/api/me")).json()["calendar"]
    assert (me["status"], me["study_calendar_id"], me["busy_calendar_ids"]) == (
        "active",
        STUDY_ID,
        ["primary"],
    )
    assert (await client.get("/api/calendar/status")).json() == me


async def test_connect_needs_both_scopes_and_the_same_account(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    await sign_in(client, fake_google)
    r = await connect(client, fake_google, scope="openid email " + google.CALENDAR_SCOPES[0])
    assert r.headers["location"] == "/settings?calendar=missing_scopes"
    params = await start(client, "/api/calendar/connect")
    r = await finish_login(
        client, fake_google, params, "/api/calendar/callback", tokens=TOKENS, sub="someone-else"
    )
    assert r.headers["location"] == "/settings?calendar=failed"
    assert (await client.get("/api/me")).json()["calendar"]["status"] == "not_connected"


async def test_access_tokens_refresh_on_demand_and_on_401(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    await sign_in(client, fake_google)
    await connect(client, fake_google)
    uid = await user_id(fake_google)
    assert await auth_service.google_access_token(uid) == "ya29.access-secret"  # cached

    def refresh(request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        assert (form["grant_type"], form["refresh_token"]) == ("refresh_token", "1//refresh-secret")
        return httpx.Response(
            200, json={"access_token": f"ya29.new-{refresh_calls()}", "expires_in": 3599}
        )

    def refresh_calls() -> int:
        return fake_google.token_route.call_count

    fake_google.token_route.side_effect = refresh
    await expire_access_token(fake_google)
    first = await auth_service.google_access_token(uid)
    assert first.startswith("ya29.new-")
    assert await auth_service.google_access_token(uid) == first  # cached again
    calls_before = fake_google.token_route.call_count

    route = fake_google.mock.get(f"{CALENDAR_API}/calendars/x")
    route.side_effect = [httpx.Response(401), httpx.Response(200, json={"id": "x"})]
    response = await google_client.request(uid, "GET", "/calendars/x")
    assert response.status_code == 200
    assert fake_google.token_route.call_count == calls_before + 1
    assert route.calls.last.request.headers["authorization"] != f"Bearer {first}"


async def test_invalid_grant_sets_needs_reconnect(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    await sign_in(client, fake_google)
    await connect(client, fake_google)
    await expire_access_token(fake_google)
    fake_google.token_route.side_effect = None
    fake_google.token_route.respond(400, json={"error": "invalid_grant"})
    with pytest.raises(CalendarNotConnected):
        await auth_service.google_access_token(await user_id(fake_google))
    cred = await credential(fake_google)
    assert cred.status == CredentialStatus.needs_reconnect
    assert cred.access_token_ct is None
    event = await assert_emitted("CalendarDisconnected", reason="invalid_grant")
    assert event.user_id == cred.user_id
    assert (await client.get("/api/me")).json()["calendar"]["status"] == "needs_reconnect"


async def test_disconnect_revokes_wipes_and_emits(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    await connect(client, fake_google)
    r = await client.post("/api/calendar/disconnect", headers=csrf)
    assert r.status_code == 204, r.text
    revoked = parse_qs(fake_google.revoke_route.calls.last.request.content.decode())
    assert revoked == {"token": ["1//refresh-secret"]}
    cred = await credential(fake_google)
    assert (cred.status, cred.refresh_token_ct, cred.access_token_ct) == (
        CredentialStatus.revoked,
        b"",
        None,
    )
    event = await assert_emitted("CalendarDisconnected", reason="user")
    assert event.user_id == cred.user_id
    r = await client.post("/api/calendar/disconnect", headers=csrf)
    assert (r.status_code, r.json()["code"]) == (409, "calendar_not_connected")


async def test_rotate_keys_reencrypts_with_the_active_key(
    client: httpx.AsyncClient, fake_google: FakeGoogle, monkeypatch: pytest.MonkeyPatch
) -> None:
    await sign_in(client, fake_google)
    await connect(client, fake_google)
    old_keys = json.loads(os.environ["SP_ENC_KEYS"])
    new_key = base64.b64encode(secrets.token_bytes(32)).decode()

    def use_keys(keys: dict[str, str], active: str) -> None:
        monkeypatch.setenv("SP_ENC_KEYS", json.dumps(keys))
        monkeypatch.setenv("SP_ENC_ACTIVE_KID", active)
        config.get_settings.cache_clear()
        crypto.get_keyring.cache_clear()

    try:
        use_keys({**old_keys, "t2": new_key}, "t2")
        assert await rotate() >= 1
        assert await rotate() == 0
        assert (await credential(fake_google)).key_id == "t2"
        use_keys({"t2": new_key}, "t2")  # the old key is gone
        uid = await user_id(fake_google)
        assert await auth_service.google_access_token(uid) == "ya29.access-secret"
    finally:
        monkeypatch.undo()
        config.get_settings.cache_clear()
        crypto.get_keyring.cache_clear()
