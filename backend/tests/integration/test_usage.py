"""GET /api/usage: budgets by feature, the total and recent runs (API.md 3.5)."""

from decimal import Decimal
from uuid import UUID

import httpx

from studypilot.ai.models import AiRun, ModelProvider, RunStatus
from studypilot.ai.testing import set_spend
from studypilot.core.db import transaction
from studypilot.core.time import utc_now

from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other


async def test_usage_lists_every_feature_and_recent_runs(
    client: httpx.AsyncClient, fake_google: FakeGoogle
) -> None:
    await sign_in(client, fake_google)
    user = UUID((await client.get("/api/me")).json()["user"]["id"])
    await set_spend(user, "capture", "1.25")
    await set_spend(user, "_total", "1.25")
    async with transaction() as db:
        db.add(
            AiRun(
                user_id=user,
                feature="capture",
                agent="deadline_extractor",
                model="claude-sonnet-5-5",
                provider=ModelProvider.anthropic,
                prompt_version="deadline_extractor.v1@x",
                cost_usd=Decimal("0.0302"),
                status=RunStatus.ok,
            )
        )
    usage = (await client.get("/api/usage")).json()
    assert usage["month"] == f"{utc_now():%Y-%m}"
    assert usage["total"] == {"feature": "_total", "limit_usd": "25.00", "spent_usd": "1.250000"}
    features = {f["feature"]: f for f in usage["features"]}
    assert features["capture"] == {
        "feature": "capture",
        "limit_usd": "2.00",
        "spent_usd": "1.250000",
    }
    assert features["tutor"] == {"feature": "tutor", "limit_usd": "1.50", "spent_usd": "0.000000"}
    assert list(features)[:3] == ["capture", "outline", "ingest"]  # registry order
    [run] = usage["recent_runs"]
    assert (run["agent"], run["status"], run["cost_usd"]) == (
        "deadline_extractor",
        "ok",
        "0.030200",
    )

    empty = (await client.get("/api/usage", params={"month": "2026-01"})).json()
    assert (empty["total"]["spent_usd"], empty["recent_runs"]) == ("0.000000", [])
    assert (await client.get("/api/usage", params={"month": "2026-13"})).status_code == 422
    async with new_client() as other:
        await sign_in_other(other, fake_google)
        assert (await other.get("/api/usage")).json()["recent_runs"] == []
