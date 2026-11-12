"""The `ai_runs` ledger and monthly spend (ALGORITHMS.md 17)."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import UUID

from dbos import DBOS
from sqlalchemy import func, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.ai.budget import THRESHOLD, Tokens, cost_usd, month_of
from studypilot.ai.events import BudgetExhaustedEvent, BudgetThresholdReached
from studypilot.ai.models import AiRun, Budget, ModelProvider, RunStatus
from studypilot.ai.registry import TOTAL, get_registry
from studypilot.core.db import transaction
from studypilot.core.time import utc_now
from studypilot.events import Actor, emit, new_event


@dataclass(frozen=True)
class RunRecord:
    user_id: UUID
    agent: str
    feature: str
    model: str  # registry key
    provider: ModelProvider
    prompt_version: str
    status: RunStatus
    tokens: Tokens = field(default_factory=Tokens)
    requests: int = 1
    batch: bool = False
    latency_ms: int | None = None
    error_code: str | None = None
    guardrail_flags: list[str] = field(default_factory=list[str])
    workflow_id: str | None = None
    trace_id: str | None = None


@DBOS.step()  # written once inside workflows; a plain call elsewhere
async def record_run(run: RunRecord) -> Decimal:
    """Write the ai_runs row and add its cost to this month's feature and total budgets in one
    transaction. Returns the cost."""
    today = utc_now().date()
    cost = cost_usd(run.model, run.tokens, on=today, requests=run.requests, batch=run.batch)
    async with transaction() as db:
        db.add(
            AiRun(
                user_id=run.user_id,
                feature=run.feature,
                agent=run.agent,
                model=run.model,
                provider=run.provider,
                prompt_version=run.prompt_version,
                input_tokens=run.tokens.input,
                output_tokens=run.tokens.output,
                cache_write_tokens=run.tokens.cache_write_5m + run.tokens.cache_write_1h,
                cache_read_tokens=run.tokens.cache_read,
                web_search_requests=run.tokens.web_searches,
                batch=run.batch,
                cost_usd=cost,
                latency_ms=run.latency_ms,
                status=run.status,
                error_code=run.error_code,
                guardrail_flags=run.guardrail_flags,
                workflow_id=run.workflow_id,
                trace_id=run.trace_id,
            )
        )
        if cost > 0:
            for feature in (run.feature, TOTAL):
                await _spend(db, run.user_id, month_of(today), feature, cost)
    return cost


async def _spend(db: AsyncSession, user_id: UUID, month: date, feature: str, cost: Decimal) -> None:
    """Add to the budget row, then emit each threshold event the first time it is crossed."""
    limit = get_registry().limit(feature)
    upsert = insert(Budget).values(
        user_id=user_id, month=month, feature=feature, limit_usd=limit, spent_usd=cost
    )
    await db.execute(
        upsert.on_conflict_do_update(
            index_elements=[Budget.user_id, Budget.month, Budget.feature],
            set_={
                "spent_usd": Budget.spent_usd + upsert.excluded.spent_usd,
                "limit_usd": upsert.excluded.limit_usd,
            },
        )
    )
    row = (Budget.user_id == user_id, Budget.month == month, Budget.feature == feature)
    reached = await db.execute(
        update(Budget)
        .where(
            *row,
            Budget.threshold_emitted_at.is_(None),
            Budget.spent_usd >= Budget.limit_usd * THRESHOLD,
        )
        .values(threshold_emitted_at=func.now())
        .returning(Budget.spent_usd, Budget.limit_usd)
    )
    if (crossed := reached.one_or_none()) is not None:
        spent, limit_usd = crossed
        pct = int(spent * 100 / limit_usd) if limit_usd else 100
        payload = BudgetThresholdReached(month=month, feature=feature, pct=pct)
        await emit(
            db, new_event(payload, aggregate_id=user_id, user_id=user_id, actor=Actor.system)
        )
    exhausted = await db.execute(
        update(Budget)
        .where(*row, Budget.exhausted_at.is_(None), Budget.spent_usd >= Budget.limit_usd)
        .values(exhausted_at=func.now())
        .returning(Budget.feature)
    )
    if exhausted.one_or_none() is not None:
        payload = BudgetExhaustedEvent(month=month, feature=feature)
        await emit(
            db, new_event(payload, aggregate_id=user_id, user_id=user_id, actor=Actor.system)
        )
