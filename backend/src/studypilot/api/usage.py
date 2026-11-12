"""Usage and credit balances (API.md 3.5). In the api layer because they need auth, which ai may
not import."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from studypilot.ai.usage import CreditIn, CreditOut, UsageOut, add_credit, list_credits, usage
from studypilot.auth.deps import DB, CurrentUser
from studypilot.core.time import utc_now

router = APIRouter(tags=["usage"])


@router.get("/usage")
async def get_usage(
    auth: CurrentUser,
    db: DB,
    month: Annotated[str | None, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")] = None,
) -> UsageOut:
    """Budgets by feature, the total and recent runs for `month` (YYYY-MM, default this month)."""
    first = date.fromisoformat(f"{month}-01") if month else utc_now().date().replace(day=1)
    async with db.begin():
        return await usage(db, auth.user.id, first)


@router.get("/credits")
async def get_credits(auth: CurrentUser, db: DB) -> list[CreditOut]:
    """Entered credit balances, newest first. The runway on `/usage` uses each provider's latest."""
    async with db.begin():
        return [CreditOut.model_validate(c) for c in await list_credits(db, auth.user.id)]


@router.post("/credits", status_code=201)
async def create_credit(auth: CurrentUser, data: CreditIn, db: DB) -> CreditOut:
    """A prepaid balance, e.g. $100 of Anthropic credit as of now. It replaces the provider's
    earlier balance in the runway; the earlier one stays listed."""
    async with db.begin():
        return CreditOut.model_validate(await add_credit(db, auth.user.id, data))
