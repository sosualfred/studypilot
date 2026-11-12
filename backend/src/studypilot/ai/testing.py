"""Helpers for tests of agents and budgets (AI.md 4.6). Never imported by app code."""

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel
from pydantic_ai.models.test import TestModel
from sqlalchemy.dialects.postgresql import insert

from studypilot.ai.budget import month_of
from studypilot.ai.models import Budget
from studypilot.ai.registry import get_registry
from studypilot.core.db import transaction
from studypilot.core.time import utc_now


def model_returning(output: BaseModel) -> TestModel:
    """A TestModel whose structured output is `output`; use it with `agent.override(model=...)`.
    Agents use prompted output, so the output is the JSON text of the reply."""
    return TestModel(custom_output_text=output.model_dump_json())


async def set_spend(
    user_id: UUID, feature: str, spent_usd: Decimal | str, *, month: date | None = None
) -> None:
    """Set this month's (or `month`'s) spend for a feature budget or "_total"."""
    values: dict[str, Any] = {
        "user_id": user_id,
        "month": month or month_of(utc_now().date()),
        "feature": feature,
        "limit_usd": get_registry().limit(feature),
        "spent_usd": Decimal(spent_usd),
        "threshold_emitted_at": None,
        "exhausted_at": None,
    }
    upsert = insert(Budget).values(**values)
    async with transaction() as db:
        await db.execute(
            upsert.on_conflict_do_update(
                index_elements=[Budget.user_id, Budget.month, Budget.feature],
                set_={
                    k: upsert.excluded[k]
                    for k in ("spent_usd", "threshold_emitted_at", "exhausted_at")
                },
            )
        )
