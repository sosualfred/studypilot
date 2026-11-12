"""Deadline mirror to the Study calendar against a mocked Calendar API (P0-13)."""

from dataclasses import dataclass
from urllib.parse import quote
from uuid import UUID

import httpx
import pytest
import respx
from respx.patterns import M
from sqlalchemy import select, update

from studypilot.calendar.mirror import google_event_id
from studypilot.capture.models import AcademicEvent
from studypilot.core.db import transaction
from studypilot.events.models import EventRow

from .events_harness import drain
from .google_fake import CALENDAR_API, STUDY_ID, FakeGoogle, connect, sign_in

pytestmark = pytest.mark.usefixtures("dbos_worker")
EVENTS = f"{CALENDAR_API}/calendars/{quote(STUDY_ID, safe='')}/events"


@dataclass
class CalendarMock:
    insert: respx.Route
    get: respx.Route
    put: respx.Route
    delete: respx.Route

    def calls(self) -> list[str]:
        return [
            m
            for m, r in (
                ("insert", self.insert),
                ("get", self.get),
                ("put", self.put),
                ("delete", self.delete),
            )
            for _ in r.calls
        ]


@pytest.fixture
def calendar(fake_google: FakeGoogle) -> CalendarMock:
    fake_google.mock.post(f"{CALENDAR_API}/calendars").respond(json={"id": STUDY_ID})
    fake_google.mock.get(f"{CALENDAR_API}/calendars/{quote(STUDY_ID, safe='')}").respond(
        json={"id": STUDY_ID}
    )
    event_url = M(url__regex=rf"{EVENTS}/d[0-9a-v]{{26}}$")
    return CalendarMock(
        insert=fake_google.mock.post(EVENTS).respond(200, json={}),
        get=fake_google.mock.route(event_url, method="GET"),
        put=fake_google.mock.route(event_url, method="PUT").respond(200, json={}),
        delete=fake_google.mock.route(event_url, method="DELETE").respond(204),
    )


@pytest.fixture
async def csrf(
    client: httpx.AsyncClient, fake_google: FakeGoogle, calendar: CalendarMock
) -> dict[str, str]:
    token = await sign_in(client, fake_google)
    await connect(client, fake_google)  # drains: the Study calendar exists
    return {"x-csrf-token": token}


async def confirm(client: httpx.AsyncClient, csrf: dict[str, str], **fields: object) -> str:
    body = {
        "type": "midterm",
        "title": "Midterm",
        "start_at": "2027-02-20T23:00:00Z",
        "end_at": "2027-02-21T01:00:00Z",
        **fields,
    }
    r = await client.post("/api/academic-events", json=body, headers=csrf)
    assert r.status_code == 201, r.text
    await drain()
    return r.json()["id"]


async def mirror_state(event_id: str) -> tuple[str | None, bool]:
    async with transaction() as db:
        event = await db.get_one(AcademicEvent, UUID(event_id))
    return event.gcal_event_id, event.calendar_mirror


async def test_insert_update_and_delete_carry_the_right_bodies(
    client: httpx.AsyncClient, csrf: dict[str, str], calendar: CalendarMock
) -> None:
    event_id = await confirm(client, csrf, location="H-110")
    sent = calendar.insert.calls.last.request
    body = httpx.Response(200, content=sent.content).json()
    assert body["id"] == google_event_id(UUID(event_id))
    assert (body["summary"], body["location"], body["transparency"]) == (
        "Midterm: Midterm",
        "H-110",
        "opaque",
    )
    assert body["start"] == {"dateTime": "2027-02-20T18:00:00-05:00", "timeZone": "America/Toronto"}
    assert body["extendedProperties"]["private"]["sp_version"] == "1"
    assert sent.headers["authorization"] == "Bearer ya29.access-secret"
    assert await mirror_state(event_id) == (google_event_id(UUID(event_id)), True)

    calendar.get.respond(
        json={"status": "confirmed", "extendedProperties": {"private": {"sp_version": "1"}}}
    )
    await client.patch(f"/api/academic-events/{event_id}", json={"location": "H-920"}, headers=csrf)
    await drain()
    updated = httpx.Response(200, content=calendar.put.calls.last.request.content).json()
    assert (updated["location"], updated["extendedProperties"]["private"]["sp_version"]) == (
        "H-920",
        "2",
    )

    await client.delete(f"/api/academic-events/{event_id}", headers=csrf)
    await drain()
    assert calendar.delete.call_count == 1
    assert calendar.calls() == ["insert", "get", "put", "delete"]
    assert await mirror_state(event_id) == (None, True)


async def test_duplicate_delivery_changes_nothing(
    client: httpx.AsyncClient, csrf: dict[str, str], calendar: CalendarMock
) -> None:
    event_id = await confirm(client, csrf)
    async with transaction() as db:  # deliver the DeadlineConfirmed event again
        await db.execute(
            update(EventRow)
            .where(EventRow.type == "DeadlineConfirmed", EventRow.aggregate_id == UUID(event_id))
            .values(dispatched_at=None)
        )
    await drain()
    assert calendar.calls() == ["insert"]
    # A change that Google already has (same sp_version) is not sent again.
    await client.patch(
        f"/api/academic-events/{event_id}", json={"title": "Midterm exam"}, headers=csrf
    )
    calendar.get.respond(
        json={"status": "confirmed", "extendedProperties": {"private": {"sp_version": "2"}}}
    )
    await drain()
    assert calendar.calls() == ["insert", "get"]


async def test_409_on_insert_falls_back_to_update(
    client: httpx.AsyncClient, csrf: dict[str, str], calendar: CalendarMock
) -> None:
    calendar.insert.respond(409, json={"error": {"errors": [{"reason": "duplicate"}]}})
    event_id = await confirm(client, csrf)
    restored = httpx.Response(200, content=calendar.put.calls.last.request.content).json()
    assert (restored["status"], restored["id"]) == ("confirmed", google_event_id(UUID(event_id)))
    assert await mirror_state(event_id) == (google_event_id(UUID(event_id)), True)


@pytest.mark.parametrize(
    "deleted", [httpx.Response(404), httpx.Response(200, json={"status": "cancelled"})]
)
async def test_a_user_deleted_event_is_never_recreated(
    client: httpx.AsyncClient, csrf: dict[str, str], calendar: CalendarMock, deleted: httpx.Response
) -> None:
    event_id = await confirm(client, csrf)
    calendar.get.mock(return_value=deleted)
    await client.patch(f"/api/academic-events/{event_id}", json={"location": "H-920"}, headers=csrf)
    await drain()
    assert await mirror_state(event_id) == (google_event_id(UUID(event_id)), False)
    await client.patch(f"/api/academic-events/{event_id}", json={"location": "H-110"}, headers=csrf)
    await drain()
    assert calendar.calls() == ["insert", "get"]  # no PUT, and nothing after the stop


async def test_without_a_calendar_the_consumer_logs_and_exits(
    client: httpx.AsyncClient,
    fake_google: FakeGoogle,
    calendar: CalendarMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    csrf = {"x-csrf-token": await sign_in(client, fake_google)}  # signed in, never connected
    r = await client.post(
        "/api/academic-events",
        json={"type": "quiz", "title": "Quiz", "start_at": "2027-02-01T15:00:00Z"},
        headers=csrf,
    )
    await drain()  # fails on any errored workflow
    assert calendar.calls() == []
    assert "deadline_not_mirrored" in caplog.text
    async with transaction() as db:
        event = await db.scalar(
            select(AcademicEvent).where(AcademicEvent.id == UUID(r.json()["id"]))
        )
    assert event is not None
    assert event.gcal_event_id is None
