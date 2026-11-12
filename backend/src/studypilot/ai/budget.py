"""Run cost, budget pre-checks and the 80% downgrade (ALGORITHMS.md 17). Spend is recorded by
`ledger.record_run`."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from dbos import DBOS
from pydantic_ai.usage import RunUsage
from sqlalchemy import select

from studypilot.ai.models import Budget, ModelProvider
from studypilot.ai.registry import TOTAL, get_registry
from studypilot.core.db import transaction
from studypilot.core.errors import BudgetExhausted
from studypilot.core.time import utc_now

MTOK = Decimal(1_000_000)
THRESHOLD = Decimal("0.8")
ESSENTIAL_OVERFLOW = Decimal("1.10")


@dataclass(frozen=True)
class Tokens:
    input: int = 0  # not cached
    cache_write_5m: int = 0
    cache_write_1h: int = 0
    cache_read: int = 0
    output: int = 0
    web_searches: int = 0

    @property
    def prompt(self) -> int:
        return self.input + self.cache_write_5m + self.cache_write_1h + self.cache_read

    @classmethod
    def from_usage(cls, usage: RunUsage) -> "Tokens":
        """Pydantic AI counts cache reads and writes inside `input_tokens`; split them out."""
        writes = usage.cache_write_tokens
        return cls(
            input=max(usage.input_tokens - usage.cache_read_tokens - writes, 0),
            cache_write_5m=writes - usage.cache_write_1h_tokens,
            cache_write_1h=usage.cache_write_1h_tokens,
            cache_read=usage.cache_read_tokens,
            output=usage.output_tokens,
            web_searches=int(usage.details.get("web_search_requests", 0)),
        )


def month_of(day: date) -> date:
    return day.replace(day=1)


def cost_usd(
    model_key: str, tokens: Tokens, *, on: date, requests: int = 1, batch: bool = False
) -> Decimal:
    """USD for a run. The long-prompt tier is per request; a multi-request run is priced on its
    average prompt size."""
    registry = get_registry()
    model = registry.models[model_key]
    p = model.prices(on, tokens.prompt // max(requests, 1))
    cost = (
        tokens.input * p.input
        + tokens.cache_write_5m * p.cache_write_5m
        + tokens.cache_write_1h * p.cache_write_1h
        + tokens.cache_read * p.cache_read
        + tokens.output * p.output
    ) / MTOK
    if batch:
        cost *= model.batch_discount
    if model.provider == ModelProvider.anthropic:
        cost += tokens.web_searches * registry.web_search.anthropic_usd_per_search
    return cost.quantize(Decimal("0.000001"))


@DBOS.step()  # deterministic on replay inside workflows; a plain call elsewhere
async def precheck(user_id: UUID, agent: str, prompt_tokens: int) -> str:
    """The registry key of the model to run. Past 80% of the feature or total budget, the role
    downgrades unless the agent is `no_downgrade`. Raises BudgetExhausted when the run's estimate
    would pass a budget; essential agents may use 10% more."""
    registry = get_registry()
    spec = registry.agents[agent]
    month = month_of(utc_now().date())
    budgets = (spec.feature, TOTAL)
    async with transaction() as db:
        rows = await db.execute(
            select(Budget.feature, Budget.spent_usd).where(
                Budget.user_id == user_id, Budget.month == month, Budget.feature.in_(budgets)
            )
        )
        spent = {f: Decimal(0) for f in budgets} | {f: usd for f, usd in rows}
    limits = {f: registry.limit(f) for f in budgets}
    role = spec.role
    if not spec.no_downgrade and any(spent[f] >= limits[f] * THRESHOLD for f in budgets):
        role = registry.budgets.downgrade_at_threshold.get(role, role)
    model_key, _ = registry.model(role)
    estimate = cost_usd(
        model_key, Tokens(input=prompt_tokens, output=spec.max_output_tokens), on=month
    )
    allowance = ESSENTIAL_OVERFLOW if spec.essential else Decimal(1)
    for f in budgets:
        if spent[f] + estimate > limits[f] * allowance:
            name = "total" if f == TOTAL else f
            raise BudgetExhausted(f"The monthly AI budget for {name} is used up.")
    return model_key
