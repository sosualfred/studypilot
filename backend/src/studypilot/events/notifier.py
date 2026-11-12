"""Live fan-out for the SSE stream (EVENTS.md 8): one LISTEN connection per API process, opened
on the first subscription, delivering each NOTIFY to that user's open streams."""

import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, cast
from uuid import UUID

import asyncpg  # pyright: ignore[reportMissingTypeStubs]
import structlog
from sqlalchemy.engine import make_url

from studypilot.core.config import get_settings
from studypilot.events.outbox import CHANNEL

log = structlog.get_logger("studypilot.events")
QUEUE_SIZE = 100  # a stream that falls this far behind is ended; the browser replays on reconnect

type Notice = dict[str, Any]
type Inbox = asyncio.Queue[Notice | None]  # None ends the stream


class Notifier:
    def __init__(self) -> None:
        self._conn: Any = None  # asyncpg ships without complete type hints
        self._lock = asyncio.Lock()
        self._inboxes: dict[str, set[Inbox]] = {}

    async def _listen(self) -> None:
        async with self._lock:
            if self._conn is not None and not self._conn.is_closed():
                return
            dsn = make_url(get_settings().database_url).set(drivername="postgresql")
            self._conn = await cast(Any, asyncpg).connect(dsn.render_as_string(hide_password=False))
            await self._conn.add_listener(CHANNEL, self._deliver)
            self._conn.add_termination_listener(self._lost)

    def _deliver(self, _conn: object, _pid: int, _channel: str, payload: str) -> None:
        notice: Notice = json.loads(payload)
        for inbox in list(self._inboxes.get(str(notice.get("user_id")), ())):
            try:
                inbox.put_nowait(notice)
            except asyncio.QueueFull:
                self._end(inbox)

    def _lost(self, _conn: object) -> None:
        log.warning("sse_listener_lost")  # every stream ends; browsers reconnect and replay
        for inboxes in list(self._inboxes.values()):
            for inbox in list(inboxes):
                self._end(inbox)

    def _end(self, inbox: Inbox) -> None:
        for inboxes in self._inboxes.values():
            inboxes.discard(inbox)
        while not inbox.empty():
            inbox.get_nowait()
        inbox.put_nowait(None)

    def subscribed(self, user_id: UUID) -> int:
        return len(self._inboxes.get(str(user_id), ()))

    @asynccontextmanager
    async def subscribe(self, user_id: UUID) -> AsyncGenerator[Inbox]:
        await self._listen()
        inbox: Inbox = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._inboxes.setdefault(str(user_id), set()).add(inbox)
        try:
            yield inbox
        finally:
            self._inboxes.get(str(user_id), set()).discard(inbox)

    async def close(self) -> None:
        if self._conn is not None and not self._conn.is_closed():
            await self._conn.close()


notifier = Notifier()
