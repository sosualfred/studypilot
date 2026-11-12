"""Usage (API.md 3.5). In the api layer because it needs auth, which ai may not import."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from studypilot.ai.usage import UsageOut, usage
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
