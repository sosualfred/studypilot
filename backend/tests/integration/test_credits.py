"""Credit balances and runway (M-03, ALGORITHMS.md 17): the acceptance case by hand."""

from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID

import httpx

from studypilot.ai.models import AiRun, ModelProvider, RunStatus
from studypilot.core.db import transaction
from studypilot.core.time import utc_now

from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other


async def seed_runs(user: UUID, runs: list[tuple[str, ModelProvider, str, str]]) -> None:
    """(when, provider, model, cost): `when` is days ago, or an ISO time."""
    now = utc_now()
    async with transaction() as db:
        for when, provider, model, cost in runs:
            at = now - timedelta(days=int(when)) if when.isdigit() else datetime.fromisoformat(when)
            db.add(
                AiRun(
                    user_id=user,
                    feature="capture",
                    agent="deadline_extractor",
                    model=model,
                    provider=provider,
                    prompt_version="v1",
                    cost_usd=Decimal(cost),
                    status=RunStatus.ok,
                    created_at=at,
                )
            )


async def test_runway_matches_a_hand_calculation(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    user = UUID((await client.get("/api/me")).json()["user"]["id"])
    a, g = ModelProvider.anthropic, ModelProvider.google
    await seed_runs(
        user,
        [
            ("45", a, "claude-sonnet-5-5", "5"),  # before the balance: not subtracted
            ("35", a, "claude-sonnet-5-5", "10"),  # subtracted, but older than 30 days
            ("10", a, "claude-haiku-5-5", "6"),
            ("2", a, "claude-sonnet-5-5", "4"),
            ("5", g, "gemini-flash", "3"),  # another provider
            ("2026-01-15T12:00:00Z", a, "claude-sonnet-5-5", "0.03"),
            ("2026-01-16T12:00:00Z", a, "claude-sonnet-5-5", "0.03"),
            ("2026-01-17T12:00:00Z", g, "gemini-flash", "0.01"),
        ],
    )
    as_of = (utc_now() - timedelta(days=40)).isoformat()
    body = {"provider": "anthropic", "starting_usd": "100", "as_of": as_of}
    r = await client.post("/api/credits", json=body, headers=csrf)
    assert (r.status_code, r.json()["starting_usd"]) == (201, "100.00"), r.text

    # By hand: spent since the balance 10 + 6 + 4 = 20, so 80 remain; the last 30 days
    # spent 6 + 4 = 10, so 80 / 10 = 8 months.
    [anthropic] = (await client.get("/api/usage")).json()["credits"]
    assert {k: v for k, v in anthropic.items() if k != "as_of"} == {
        "provider": "anthropic",
        "starting_usd": "100.00",
        "expires_on": None,
        "spent_usd": "20.000000",
        "remaining_usd": "80.000000",
        "burn_30d_usd": "10.000000",
        "runway_months": "8.0",
    }

    # A newer balance replaces it: 50 - 4 = 46 remain, 4.6 months.
    newer = {**body, "starting_usd": "50", "as_of": (utc_now() - timedelta(days=5)).isoformat()}
    assert (await client.post("/api/credits", json=newer, headers=csrf)).status_code == 201
    # An expired credit has nothing left.
    yesterday = (utc_now() - timedelta(days=1)).date().isoformat()
    expired = {"provider": "google", "starting_usd": "20", "as_of": as_of, "expires_on": yesterday}
    assert (await client.post("/api/credits", json=expired, headers=csrf)).status_code == 201
    credits = {c["provider"]: c for c in (await client.get("/api/usage")).json()["credits"]}
    assert (credits["anthropic"]["remaining_usd"], credits["anthropic"]["runway_months"]) == (
        "46.000000",
        "4.6",
    )
    assert (credits["google"]["remaining_usd"], credits["google"]["runway_months"]) == (
        "0.000000",
        "0.0",
    )

    january = (await client.get("/api/usage", params={"month": "2026-01"})).json()
    assert january["models"] == [
        {"model": "claude-sonnet-5-5", "runs": 2, "cost_usd": "0.060000"},
        {"model": "gemini-flash", "runs": 1, "cost_usd": "0.010000"},
    ]


async def test_balances_are_listed_validated_and_scoped(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    now = utc_now().isoformat()
    for provider in ("anthropic", "google"):
        body = {"provider": provider, "starting_usd": "25.5", "as_of": now, "note": "Console"}
        assert (await client.post("/api/credits", json=body, headers=csrf)).status_code == 201
    listed = (await client.get("/api/credits")).json()
    assert [(c["provider"], c["starting_usd"], c["note"]) for c in listed] == [
        ("google", "25.50", "Console"),
        ("anthropic", "25.50", "Console"),
    ]  # newest first

    for bad in (
        {"provider": "openai", "starting_usd": "10", "as_of": now},
        {"provider": "anthropic", "starting_usd": "0", "as_of": now},
        {"provider": "anthropic", "starting_usd": "10.001", "as_of": now},
        {"provider": "anthropic", "starting_usd": "10", "as_of": "2026-11-12T10:00:00"},
    ):
        assert (await client.post("/api/credits", json=bad, headers=csrf)).status_code == 422, bad
    body = {"provider": "anthropic", "starting_usd": "10", "as_of": now}
    assert (await client.post("/api/credits", json=body)).status_code == 403  # no CSRF token
    async with new_client() as other:
        await sign_in_other(other, fake_google)
        assert (await other.get("/api/credits")).json() == []
        assert (await other.get("/api/usage")).json()["credits"] == []
