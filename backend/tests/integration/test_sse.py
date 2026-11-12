"""Server-sent events over a real socket (P0-14): httpx's ASGI transport buffers whole
responses, so the endless stream is served by uvicorn in the test loop."""

import asyncio
import json
import time
from collections.abc import AsyncIterator
from uuid import UUID

import httpx
import pytest
import uvicorn
from sqlalchemy import select

from studypilot.api import sse
from studypilot.api.app import create_app
from studypilot.auth.sessions import SESSION_COOKIE
from studypilot.core.db import transaction
from studypilot.events.models import EventRow
from studypilot.events.notifier import notifier

from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other


@pytest.fixture
async def live(fake_google: FakeGoogle) -> AsyncIterator[str]:
    server = uvicorn.Server(
        uvicorn.Config(create_app(), host="127.0.0.1", port=0, lifespan="off", log_level="warning")
    )
    fake_google.mock.route(host="127.0.0.1").pass_through()  # real calls to this server
    task = asyncio.create_task(server.serve())
    while not server.started:  # noqa: ASYNC110  # uvicorn exposes a flag, not an event
        await asyncio.sleep(0.02)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    await task
    await notifier.close()


class Frames:
    def __init__(self, response: httpx.Response) -> None:
        self._lines = response.aiter_lines()

    async def next(self, within: float = 1.0, *, skip_pings: bool = True) -> dict[str, str]:
        frame: dict[str, str] = {}
        async with asyncio.timeout(within):
            async for line in self._lines:
                if line.startswith(":"):
                    if not skip_pings:
                        return {"comment": line}
                    continue
                if line == "":
                    if frame:
                        return frame
                    continue
                key, _, value = line.partition(": ")
                frame[key] = value
        raise AssertionError("stream ended")


async def user_of(client: httpx.AsyncClient) -> UUID:
    return UUID((await client.get("/api/me")).json()["user"]["id"])


async def subscribed(user: UUID) -> None:
    async with asyncio.timeout(2):
        while notifier.subscribed(user) == 0:  # noqa: ASYNC110  # another task subscribes
            await asyncio.sleep(0.01)


def stream_headers(client: httpx.AsyncClient, last_event_id: int | None = None) -> dict[str, str]:
    headers = {
        "cookie": f"{SESSION_COOKIE}={client.cookies[SESSION_COOKIE]}"
    }  # Secure cookie, http
    return headers | ({"last-event-id": str(last_event_id)} if last_event_id is not None else {})


async def new_course(client: httpx.AsyncClient, csrf: dict[str, str], code: str) -> str:
    r = await client.post("/api/courses", json={"code": code, "term": "2027-winter"}, headers=csrf)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_events_arrive_live_and_only_for_their_user(
    client: httpx.AsyncClient, fake_google: FakeGoogle, live: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sse, "HEARTBEAT_SECONDS", 0.3)
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    user = await user_of(client)
    async with (
        httpx.AsyncClient(base_url=live, timeout=5) as http,
        http.stream("GET", "/api/events/stream", headers=stream_headers(client)) as response,
    ):
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        frames = Frames(response)
        await subscribed(user)
        assert await frames.next(within=1.0, skip_pings=False) == {"comment": ": ping"}
        async with new_client() as other:  # another user's event must never show up here
            other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
            await new_course(other, other_csrf, "COMP 6231")
        started = time.monotonic()
        course = await new_course(client, csrf, "SOEN 6441")
        frame = await frames.next(within=1.0)
        assert time.monotonic() - started < 1.0
        data = json.loads(frame["data"])
        assert (frame["event"], data["type"], data["aggregate_type"]) == (
            "domain",
            "CourseCreated",
            "course",
        )
        assert (data["aggregate_id"], data["course_id"]) == (course, course)
        assert set(data) == {"event_id", "type", "aggregate_type", "aggregate_id", "course_id"}
        assert int(frame["id"]) > 0


async def test_reconnecting_with_last_event_id_replays_what_was_missed(
    client: httpx.AsyncClient, fake_google: FakeGoogle, live: str
) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}
    seen = await new_course(client, csrf, "SOEN 6011")
    async with transaction() as db:
        last = await db.scalar(
            select(EventRow.global_seq).where(EventRow.aggregate_id == UUID(seen))
        )
    missed = [await new_course(client, csrf, code) for code in ("SOEN 6431", "SOEN 6461")]
    async with new_client() as other:
        await new_course(
            other, {"x-csrf-token": await sign_in_other(other, fake_google)}, "COMP 6481"
        )
    async with (
        httpx.AsyncClient(base_url=live, timeout=5) as http,
        http.stream("GET", "/api/events/stream", headers=stream_headers(client, last)) as response,
    ):
        frames = Frames(response)
        replayed = [json.loads((await frames.next())["data"])["aggregate_id"] for _ in missed]
        assert replayed == missed
        await subscribed(await user_of(client))
        live_course = await new_course(client, csrf, "SOEN 7481")
        assert json.loads((await frames.next())["data"])["aggregate_id"] == live_course


async def test_the_stream_needs_a_session(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/events/stream")
    assert (r.status_code, r.json()["code"]) == (401, "unauthenticated")
