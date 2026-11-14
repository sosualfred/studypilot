"""AI ledger and budgets (DATA_MODEL.md 10)."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import ForeignKey, Index, Numeric, false, text
from sqlalchemy.orm import Mapped, mapped_column

from studypilot.core.db import PK, Base, CreatedAt, StrEnumType, UserId, enum_check


class ModelProvider(StrEnum):
    anthropic = "anthropic"
    google = "google"
    openai = "openai"
    local = "local"


class CreditProvider(StrEnum):
    anthropic = "anthropic"
    google = "google"


class RunStatus(StrEnum):
    ok = "ok"
    error = "error"
    blocked_budget = "blocked_budget"
    validation_failed = "validation_failed"


class AiRun(Base):
    __tablename__ = "ai_runs"
    __table_args__ = (
        enum_check("provider", ModelProvider),
        enum_check("status", RunStatus),
        Index(None, "user_id", "created_at"),
        Index(None, "user_id", "feature", "created_at"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    feature: Mapped[str]
    agent: Mapped[str]
    model: Mapped[str]  # registry key, e.g. "claude-sonnet-5-5"
    provider: Mapped[ModelProvider] = mapped_column(StrEnumType(ModelProvider))
    prompt_version: Mapped[str]
    input_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    output_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    cache_write_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    cache_read_tokens: Mapped[int] = mapped_column(server_default=text("0"))
    web_search_requests: Mapped[int] = mapped_column(server_default=text("0"))
    batch: Mapped[bool] = mapped_column(server_default=false())
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int | None]
    status: Mapped[RunStatus] = mapped_column(StrEnumType(RunStatus))
    error_code: Mapped[str | None]
    guardrail_flags: Mapped[list[str]] = mapped_column(server_default=text("'{}'"))
    workflow_id: Mapped[str | None]
    trace_id: Mapped[str | None]
    created_at: Mapped[CreatedAt]


class Budget(Base):
    __tablename__ = "budgets"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    month: Mapped[date] = mapped_column(primary_key=True)  # first day of the month, UTC
    feature: Mapped[str] = mapped_column(primary_key=True)  # "_total" for the overall cap
    limit_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    spent_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), server_default=text("0"))
    threshold_emitted_at: Mapped[datetime | None]
    exhausted_at: Mapped[datetime | None]


class CreditBalance(Base):
    """Prepaid credit the user entered, e.g. $100 Anthropic (ALGORITHMS.md 17). Spend after
    `as_of` is subtracted; each provider's latest balance is the current one."""

    __tablename__ = "credit_balances"
    __table_args__ = (
        enum_check("provider", CreditProvider),
        Index(None, "user_id", "provider", "as_of"),
    )

    id: Mapped[PK]
    user_id: Mapped[UserId]
    provider: Mapped[CreditProvider] = mapped_column(StrEnumType(CreditProvider))
    starting_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    as_of: Mapped[datetime]
    expires_on: Mapped[date | None]
    note: Mapped[str | None]
    created_at: Mapped[CreatedAt]
