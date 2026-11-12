"""The usage page: this month's budgets by feature and recent runs (API.md 3.5). Credit runway
is MVP (M-03)."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.ai.models import AiRun, Budget, RunStatus
from studypilot.ai.registry import TOTAL, get_registry

RECENT_RUNS = 20
CENTS, MICROS = Decimal("0.01"), Decimal("0.000001")  # one format for every row


class BudgetUse(BaseModel):
    feature: str  # "_total" for the overall cap
    limit_usd: Decimal
    spent_usd: Decimal


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    feature: str
    agent: str
    model: str
    status: RunStatus
    cost_usd: Decimal


class UsageOut(BaseModel):
    month: str  # "2026-11"
    total: BudgetUse
    features: list[BudgetUse]  # every configured feature, in registry order
    recent_runs: list[RunOut]  # the month's latest runs


async def usage(db: AsyncSession, user_id: UUID, month: date) -> UsageOut:
    """`month` is its first day. Stored rows keep the limit that applied; features without spend
    show the current limit and $0."""
    rows = {
        b.feature: b
        for b in await db.scalars(
            select(Budget).where(Budget.user_id == user_id, Budget.month == month)
        )
    }
    registry = get_registry()

    def use(feature: str) -> BudgetUse:
        row = rows.get(feature)
        limit = row.limit_usd if row else registry.limit(feature)
        spent = row.spent_usd if row else Decimal(0)
        return BudgetUse(
            feature=feature, limit_usd=limit.quantize(CENTS), spent_usd=spent.quantize(MICROS)
        )

    next_month = date(month.year + month.month // 12, month.month % 12 + 1, 1)
    runs = await db.scalars(
        select(AiRun)
        .where(
            AiRun.user_id == user_id,
            AiRun.created_at >= month,
            AiRun.created_at < next_month,
        )
        .order_by(AiRun.created_at.desc())
        .limit(RECENT_RUNS)
    )
    return UsageOut(
        month=f"{month:%Y-%m}",
        total=use(TOTAL),
        features=[use(f) for f in registry.budgets.feature_usd],
        recent_runs=[RunOut.model_validate(r) for r in runs],
    )
