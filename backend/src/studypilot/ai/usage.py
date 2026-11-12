"""The usage page: this month's budgets by feature, spend by model, recent runs and the credit
runway (API.md 3.5, ALGORITHMS.md 17)."""

from datetime import date, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from studypilot.ai.models import (
    AiRun,
    Budget,
    CreditBalance,
    CreditProvider,
    ModelProvider,
    RunStatus,
)
from studypilot.ai.registry import TOTAL, get_registry
from studypilot.core.time import utc_now

RECENT_RUNS = 20
CENTS, MICROS = Decimal("0.01"), Decimal("0.000001")  # one format for every row
TENTH = Decimal("0.1")
MAX_RUNWAY_MONTHS = 12  # beyond this the page says "more than 12 months"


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


class ModelUse(BaseModel):
    model: str
    runs: int
    cost_usd: Decimal


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENTS)  # "100" is echoed as stored, "100.00"


class CreditIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: CreditProvider
    starting_usd: Annotated[
        Decimal, Field(gt=0, max_digits=10, decimal_places=2), AfterValidator(_cents)
    ]
    as_of: AwareDatetime  # spend after this is subtracted
    expires_on: date | None = None
    note: Annotated[str, Field(max_length=200)] | None = None


class CreditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider: CreditProvider
    starting_usd: Decimal
    as_of: datetime
    expires_on: date | None
    note: str | None
    created_at: datetime


class CreditRunway(BaseModel):
    """A provider's latest balance, what is left of it and how long that lasts."""

    provider: CreditProvider
    starting_usd: Decimal
    as_of: datetime
    expires_on: date | None
    spent_usd: Decimal  # since as_of
    remaining_usd: Decimal  # 0 once the credit has expired
    burn_30d_usd: Decimal  # spend in the last 30 days
    runway_months: Decimal | None  # null: more than 12 months


class UsageOut(BaseModel):
    month: str  # "2026-11"
    total: BudgetUse
    features: list[BudgetUse]  # every configured feature, in registry order
    models: list[ModelUse]  # the month's spend by model, largest first
    recent_runs: list[RunOut]  # the month's latest runs
    credits: list[CreditRunway]  # one per provider with a balance; not tied to `month`


def runway(remaining: Decimal, burn_30d: Decimal) -> Decimal | None:
    """Months left at the last 30 days' spend, rounded down to a tenth (ALGORITHMS.md 17). None
    when nothing was spent or it is more than 12 months."""
    if remaining <= 0:
        return Decimal(0).quantize(TENTH)
    if burn_30d <= 0:
        return None
    months = remaining / burn_30d
    return None if months > MAX_RUNWAY_MONTHS else months.quantize(TENTH, ROUND_DOWN)


async def _spent(
    db: AsyncSession, user_id: UUID, provider: CreditProvider, since: datetime
) -> Decimal:
    total = await db.scalar(
        select(func.sum(AiRun.cost_usd)).where(
            AiRun.user_id == user_id,
            AiRun.provider == ModelProvider(provider),
            AiRun.created_at >= since,
        )
    )
    return total or Decimal(0)


async def credit_runways(db: AsyncSession, user_id: UUID) -> list[CreditRunway]:
    latest = await db.scalars(
        select(CreditBalance)
        .where(CreditBalance.user_id == user_id)
        .order_by(
            CreditBalance.provider, CreditBalance.as_of.desc(), CreditBalance.created_at.desc()
        )
        .ext(distinct_on(CreditBalance.provider))
    )
    now = utc_now()
    out: list[CreditRunway] = []
    for b in latest:
        spent = await _spent(db, user_id, b.provider, b.as_of)
        burn = await _spent(db, user_id, b.provider, now - timedelta(days=30))
        expired = b.expires_on is not None and b.expires_on < now.date()
        remaining = Decimal(0) if expired else b.starting_usd - spent
        out.append(
            CreditRunway(
                provider=b.provider,
                starting_usd=b.starting_usd,
                as_of=b.as_of,
                expires_on=b.expires_on,
                spent_usd=spent.quantize(MICROS),
                remaining_usd=remaining.quantize(MICROS),
                burn_30d_usd=burn.quantize(MICROS),
                runway_months=runway(remaining, burn),
            )
        )
    return out


async def add_credit(db: AsyncSession, user_id: UUID, data: CreditIn) -> CreditBalance:
    row = CreditBalance(user_id=user_id, **data.model_dump())
    db.add(row)
    await db.flush()
    return row


async def list_credits(db: AsyncSession, user_id: UUID) -> list[CreditBalance]:
    return list(
        await db.scalars(
            select(CreditBalance)
            .where(CreditBalance.user_id == user_id)
            .order_by(CreditBalance.created_at.desc(), CreditBalance.id.desc())
        )
    )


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
    in_month = (
        AiRun.user_id == user_id,
        AiRun.created_at >= month,
        AiRun.created_at < next_month,
    )
    runs = await db.scalars(
        select(AiRun).where(*in_month).order_by(AiRun.created_at.desc()).limit(RECENT_RUNS)
    )
    cost = func.sum(AiRun.cost_usd)
    models = await db.execute(
        select(AiRun.model, func.count(), cost)
        .where(*in_month)
        .group_by(AiRun.model)
        .order_by(cost.desc(), AiRun.model)
    )
    return UsageOut(
        month=f"{month:%Y-%m}",
        total=use(TOTAL),
        features=[use(f) for f in registry.budgets.feature_usd],
        models=[
            ModelUse(model=m, runs=n, cost_usd=total.quantize(MICROS)) for m, n, total in models
        ],
        recent_runs=[RunOut.model_validate(r) for r in runs],
        credits=await credit_runways(db, user_id),
    )
