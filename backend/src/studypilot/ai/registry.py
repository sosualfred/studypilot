"""The model registry: models, prices, roles, agent settings and budgets (AI.md 3).

Loaded from `backend/config/models.yaml` and checked for consistency at load.
"""

from datetime import date
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from studypilot.ai.models import ModelProvider
from studypilot.core.config import get_settings

CONFIG = Path(__file__).resolve().parents[3] / "config" / "models.yaml"
TOTAL = "_total"  # the budgets row for the overall monthly cap


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Prices(_Strict):
    """USD per million tokens."""

    input: Decimal
    output: Decimal
    cache_write_5m: Decimal = Decimal(0)
    cache_write_1h: Decimal = Decimal(0)
    cache_read: Decimal = Decimal(0)


class ScheduledPrices(Prices):
    from_: date = Field(alias="from")


class LongPromptTier(_Strict):
    over_tokens: int
    price_per_mtok: Prices


class ModelSpec(_Strict):
    provider: ModelProvider
    pydantic_ai_id: str | None = None
    price_per_mtok: Prices | None = None
    long_prompt_tier: LongPromptTier | None = None
    price_schedule: list[ScheduledPrices] = []
    batch_discount: Decimal = Decimal(1)
    fastembed_model: str | None = None
    dimensions: int | None = None

    def prices(self, on: date, prompt_tokens: int) -> Prices:
        """Prices for one request on `on` with `prompt_tokens` (cache reads and writes included)."""
        if self.long_prompt_tier and prompt_tokens > self.long_prompt_tier.over_tokens:
            return self.long_prompt_tier.price_per_mtok
        current = self.price_per_mtok
        for change in sorted(self.price_schedule, key=lambda c: c.from_):
            if on >= change.from_:
                current = change
        if current is None:
            raise ValueError("model has no prices")
        return current


class WebSearchLimit(_Strict):
    max_uses: int


class WebFetchLimit(_Strict):
    max_uses: int
    max_content_tokens: int  # per fetched page


class AgentSpec(_Strict):
    role: str
    feature: str
    essential: bool = False  # may use the 10% overflow past a budget
    no_downgrade: bool = False  # keeps its role when a budget passes 80%
    escalate_role: str | None = None
    max_output_tokens: int
    # Anthropic's effort, or OpenAI's reasoning effort; other providers ignore it.
    effort: Literal["low", "medium", "high", "xhigh", "max"] | None = None
    web_search: WebSearchLimit | None = None
    web_fetch: WebFetchLimit | None = None


class WebSearchPrice(_Strict):
    anthropic_usd_per_search: Decimal


class Budgets(_Strict):
    monthly_total_usd: Decimal
    feature_usd: dict[str, Decimal]
    downgrade_at_threshold: dict[str, str]


class Registry(_Strict):
    models: dict[str, ModelSpec]
    web_search: WebSearchPrice
    roles: dict[str, str]
    agents: dict[str, AgentSpec]
    budgets: Budgets

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        problems = [
            f"role {r}: unknown model {m}" for r, m in self.roles.items() if m not in self.models
        ]
        for name, agent in self.agents.items():
            for role in filter(None, (agent.role, agent.escalate_role)):
                if role not in self.roles:
                    problems.append(f"agent {name}: unknown role {role}")
                elif (spec := self.models.get(self.roles[role])) and not (
                    spec.pydantic_ai_id and spec.price_per_mtok
                ):
                    problems.append(f"agent {name}: role {role} is not an LLM with prices")
            if agent.feature not in self.budgets.feature_usd:
                problems.append(f"agent {name}: feature {agent.feature} has no budget")
        for role, to in self.budgets.downgrade_at_threshold.items():
            if role not in self.roles or to not in self.roles:
                problems.append(f"downgrade {role} -> {to}: unknown role")
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def model(self, role: str) -> tuple[str, ModelSpec]:
        key = self.roles[role]
        return key, self.models[key]

    def total_limit(self) -> Decimal:
        override = get_settings().monthly_budget_usd
        return override if override is not None else self.budgets.monthly_total_usd

    def limit(self, feature: str) -> Decimal:
        return self.total_limit() if feature == TOTAL else self.budgets.feature_usd[feature]


@lru_cache
def get_registry() -> Registry:
    return Registry.model_validate(yaml.safe_load(CONFIG.read_text()))
