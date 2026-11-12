"""run_structured, the ai_runs ledger and budgets against Postgres, with TestModel (P0-08)."""

from collections.abc import Iterator
from decimal import Decimal
from uuid import UUID

import pytest
import yaml
from pydantic import BaseModel
from pydantic_ai import Agent
from sqlalchemy import func, select

from studypilot.ai import prompts, registry
from studypilot.ai.agents import define_agent
from studypilot.ai.models import AiRun, Budget, RunStatus
from studypilot.ai.run import run_structured
from studypilot.ai.testing import model_returning, set_spend
from studypilot.auth.models import User
from studypilot.core.db import transaction
from studypilot.core.errors import BudgetExhausted
from studypilot.core.ids import new_id
from studypilot.events.models import EventRow


class Answer(BaseModel):
    text: str


type Probe = Agent[None, Answer]
PROBES = {
    "probe_plain": {"role": "strong", "feature": "notes", "max_output_tokens": 500},
    "probe_essential": {
        "role": "vision",
        "feature": "capture",
        "essential": True,
        "no_downgrade": True,
        "max_output_tokens": 500,
    },
}


@pytest.fixture(scope="module")
def probes(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Probe, Probe]]:
    """Two agents from a copy of models.yaml with test entries, and prompts in a temp folder."""
    root = tmp_path_factory.mktemp("ai")
    (root / "ai" / "prompts").mkdir(parents=True)
    data = yaml.safe_load(registry.CONFIG.read_text())
    data["agents"].update(PROBES)
    (root / "models.yaml").write_text(yaml.safe_dump(data))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(registry, "CONFIG", root / "models.yaml")
        patch.setattr(prompts, "PACKAGE", root)
        registry.get_registry.cache_clear()
        agents: list[Probe] = []
        for name in PROBES:
            (root / "ai" / "prompts" / f"{name}.v1.md").write_text(f"You are {name}.")
            agents.append(
                define_agent(
                    name,
                    output_type=Answer,
                    deps_type=type(None),
                    prompt=f"ai/prompts/{name}.v1.md",
                    durable=False,
                )
            )
        yield agents[0], agents[1]
    registry.get_registry.cache_clear()


@pytest.fixture
async def user(database_url: str) -> UUID:
    async with transaction() as db:
        u = User(email=f"{new_id().hex}@example.test")
        db.add(u)
    return u.id


async def run(agent: Probe, user: UUID) -> Answer:
    with agent.override(model=model_returning(Answer(text="ok"))):
        return await run_structured(agent, "Answer.", deps=None, user_id=user)


async def runs(user: UUID) -> list[AiRun]:
    async with transaction() as db:
        return list(
            await db.scalars(select(AiRun).where(AiRun.user_id == user).order_by(AiRun.created_at))
        )


async def events(user: UUID, event_type: str, feature: str) -> int:
    async with transaction() as db:
        return (
            await db.scalar(
                select(func.count()).where(
                    EventRow.user_id == user,
                    EventRow.type == event_type,
                    EventRow.payload["feature"].astext == feature,
                )
            )
            or 0
        )


async def test_run_structured_writes_the_run_and_the_spend(
    probes: tuple[Probe, Probe], user: UUID
) -> None:
    plain, _ = probes
    assert await run(plain, user) == Answer(text="ok")
    [row] = await runs(user)
    assert (row.agent, row.feature, row.model, row.status) == (
        "probe_plain",
        "notes",
        "claude-sonnet-5-5",
        RunStatus.ok,
    )
    assert row.prompt_version.startswith("probe_plain.v1@")
    assert row.input_tokens > 0
    assert row.output_tokens > 0
    assert row.cost_usd > 0
    async with transaction() as db:
        rows = await db.execute(
            select(Budget.feature, Budget.spent_usd).where(Budget.user_id == user)
        )
        spent = {feature: usd for feature, usd in rows}
    assert spent == {"notes": row.cost_usd, "_total": row.cost_usd}


async def test_80_percent_emits_once_per_month_and_downgrades(
    probes: tuple[Probe, Probe], user: UUID
) -> None:
    plain, essential = probes
    await set_spend(user, "notes", "1.60")  # 80% of $2
    await run(plain, user)
    await run(plain, user)
    assert [r.model for r in await runs(user)] == ["claude-haiku-5-5", "claude-haiku-5-5"]
    assert await events(user, "BudgetThresholdReached", "notes") == 1
    await set_spend(user, "capture", "1.70")
    await run(essential, user)  # no_downgrade keeps its role
    assert (await runs(user))[-1].model == "claude-sonnet-5-5"


async def test_100_percent_blocks_non_essential_and_allows_essential_overflow(
    probes: tuple[Probe, Probe], user: UUID
) -> None:
    plain, essential = probes
    await set_spend(user, "notes", "2.00")
    with pytest.raises(BudgetExhausted):
        await run(plain, user)
    assert (await runs(user))[-1].status == RunStatus.blocked_budget

    await set_spend(user, "capture", "2.00")  # at the limit; essential runs use the 10% overflow
    assert await run(essential, user) == Answer(text="ok")
    assert await events(user, "BudgetExhausted", "capture") == 1
    await set_spend(user, "capture", "2.199")  # the estimate would pass $2.20
    with pytest.raises(BudgetExhausted):
        await run(essential, user)
    assert [r.status for r in await runs(user)][-1] == RunStatus.blocked_budget
    assert Decimal(0) == (await runs(user))[-1].cost_usd
