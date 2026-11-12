"""`GET /api/events/stream` (API.md 6): the user's domain events as server-sent events."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header
from fastapi.responses import StreamingResponse
from sqlalchemy import select

from studypilot.auth.deps import CurrentUser
from studypilot.core.db import transaction
from studypilot.core.time import utc_now
from studypilot.events.models import EventRow
from studypilot.events.notifier import notifier

router = APIRouter(tags=["events"])
HEARTBEAT_SECONDS = 25.0
REPLAY_WINDOW = timedelta(hours=24)
REPLAY_LIMIT = 1000
FIELDS = ("event_id", "type", "aggregate_type", "aggregate_id", "course_id")


def _message(seq: int, notice: dict[str, Any]) -> str:
    data = json.dumps({k: notice.get(k) for k in FIELDS}, separators=(",", ":"))
    return f"id: {seq}\nevent: domain\ndata: {data}\n\n"


async def _missed(user_id: UUID, after: int) -> list[tuple[int, dict[str, Any]]]:
    """The user's events after `after` from the last 24 hours, oldest first."""
    async with transaction() as db:
        rows = await db.scalars(
            select(EventRow)
            .where(
                EventRow.user_id == user_id,
                EventRow.global_seq > after,
                EventRow.occurred_at >= utc_now() - REPLAY_WINDOW,
            )
            .order_by(EventRow.global_seq)
            .limit(REPLAY_LIMIT)
        )
        return [
            (
                r.global_seq,
                {
                    "event_id": str(r.event_id),
                    "type": r.type,
                    "aggregate_type": r.aggregate_type,
                    "aggregate_id": str(r.aggregate_id),
                    "course_id": r.payload.get("course_id"),
                },
            )
            for r in rows
        ]


@router.get("/events/stream", response_class=StreamingResponse)
async def stream_events(
    auth: CurrentUser, last_event_id: Annotated[int | None, Header()] = None
) -> StreamingResponse:
    """Live events for the signed-in user. With `Last-Event-ID`, the missed ones come first."""
    user_id = auth.user.id

    async def body() -> AsyncIterator[str]:
        async with notifier.subscribe(user_id) as inbox:  # before the replay, so nothing slips by
            last = last_event_id
            if last is not None:
                for seq, notice in await _missed(user_id, last):
                    yield _message(seq, notice)
                    last = seq
            while True:
                try:
                    notice = await asyncio.wait_for(inbox.get(), timeout=HEARTBEAT_SECONDS)
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if notice is None:  # the listener dropped or this stream fell behind
                    return
                seq = int(notice["global_seq"])
                if last is not None and seq <= last:
                    continue  # already sent by the replay
                last = seq
                yield _message(seq, notice)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
