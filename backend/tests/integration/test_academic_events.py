"""Confirm flow and academic events API (P0-12). Candidates are inserted directly, so no
extraction runs here."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import func, select

from studypilot.capture.models import (
    AcademicEvent,
    Capture,
    CaptureKind,
    CaptureStatus,
    EventStatus,
)
from studypilot.core.db import transaction
from studypilot.core.ids import new_id
from studypilot.core.refs import SourceRef
from studypilot.events.models import EventRow

from .events_harness import assert_emitted
from .google_fake import FakeGoogle, new_client, sign_in, sign_in_other


@pytest.fixture
async def csrf(client: httpx.AsyncClient, fake_google: FakeGoogle) -> dict[str, str]:
    return {"x-csrf-token": await sign_in(client, fake_google)}


async def me(client: httpx.AsyncClient) -> UUID:
    return UUID((await client.get("/api/me")).json()["user"]["id"])


async def capture_with(
    client: httpx.AsyncClient, *candidates: dict[str, Any]
) -> tuple[str, list[str]]:
    """An extracted text capture holding `candidates`; returns (capture_id, candidate_ids)."""
    user = await me(client)
    capture = Capture(
        id=new_id(),
        user_id=user,
        kind=CaptureKind.text,
        status=CaptureStatus.extracted,
        text_content="x",
    )
    rows = [
        AcademicEvent(
            id=new_id(),
            user_id=user,
            capture_id=capture.id,
            status=EventStatus.candidate,
            timezone="America/Toronto",
            fingerprint="fp",
            source=SourceRef(kind="text", capture_id=capture.id),
            field_confidence={"type": 0.9},
            **fields,
        )
        for fields in candidates
    ]
    async with transaction() as db:
        db.add(capture)
        await db.flush()
        db.add_all(rows)
    return str(capture.id), [str(r.id) for r in rows]


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


async def events_for(event_type: str, aggregate: str) -> list[EventRow]:
    async with transaction() as db:
        return list(
            await db.scalars(
                select(EventRow).where(
                    EventRow.type == event_type, EventRow.aggregate_id == UUID(aggregate)
                )
            )
        )


async def test_only_confirmed_candidates_emit_deadline_confirmed(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    capture_id, (keep, drop, pending) = await capture_with(
        client,
        {"type": "assignment", "title": "Assignment 1", "due_at": at("2027-02-15T04:59")},
        {"type": "quiz", "title": "Quiz 9", "start_at": at("2027-02-01T15:00")},
        {"type": "lab", "title": "Lab 2", "start_at": at("2027-02-03T15:00")},
    )
    r = await client.patch(
        f"/api/academic-events/{pending}", json={"title": "Lab 2 report"}, headers=csrf
    )
    assert (r.status_code, r.json()["status"], r.json()["version"]) == (200, "candidate", 1)
    decisions = [
        {"candidate_id": keep, "action": "confirm", "fields": {"weight_pct": "10"}},
        {"candidate_id": drop, "action": "reject"},
    ]
    r = await client.post(
        f"/api/captures/{capture_id}/confirm", json={"decisions": decisions}, headers=csrf
    )
    assert r.status_code == 200, r.text
    assert r.json() == {"confirmed": [keep], "rejected": [drop], "merged": []}
    event = await assert_emitted("DeadlineConfirmed", academic_event_id=keep)
    assert (event.payload["weight_pct"], event.payload["version"]) == ("10.00", 1)
    for candidate in (drop, pending):
        assert await events_for("DeadlineConfirmed", candidate) == []
    listed = (await client.get("/api/academic-events")).json()
    assert [e["id"] for e in listed] == [keep]
    r = await client.post(
        f"/api/captures/{capture_id}/confirm", json={"decisions": decisions[:1]}, headers=csrf
    )
    assert (r.status_code, r.json()["code"]) == (409, "conflict")  # already reviewed


async def test_merges_and_proposed_changes_bump_the_version(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    body = {
        "type": "midterm",
        "title": "Midterm",
        "start_at": "2027-02-20T23:00:00Z",
        "end_at": "2027-02-21T01:00:00Z",
    }
    target = (await client.post("/api/academic-events", json=body, headers=csrf)).json()
    assert (target["status"], target["version"]) == ("confirmed", 1)
    capture_id, (duplicate, proposal) = await capture_with(
        client,
        {
            "type": "midterm",
            "title": "Midterm exam",
            "start_at": at("2027-02-20T23:00"),
            "location": "H-920",
        },
        {
            "type": "midterm",
            "title": "Midterm",
            "start_at": at("2027-02-20T22:00"),
            "supersedes_id": UUID(target["id"]),
        },
    )
    decisions = [
        {"candidate_id": duplicate, "action": "merge", "target_event_id": target["id"]},
        {"candidate_id": proposal, "action": "confirm"},  # confirming a proposed change merges it
    ]
    r = await client.post(
        f"/api/captures/{capture_id}/confirm", json={"decisions": decisions}, headers=csrf
    )
    assert r.status_code == 200, r.text
    assert {m["candidate_id"] for m in r.json()["merged"]} == {duplicate, proposal}
    changed = sorted(
        (await events_for("DeadlineChanged", target["id"])), key=lambda e: e.payload["version"]
    )
    assert [(e.payload["version"], e.payload["source"]) for e in changed] == [
        (2, "capture"),
        (3, "capture"),
    ]
    assert changed[0].payload["changes"] == {"location": [None, "H-920"]}
    assert list(changed[1].payload["changes"]) == ["start_at"]
    final = (await client.get("/api/academic-events")).json()
    [event] = [e for e in final if e["id"] == target["id"]]
    assert (event["version"], event["title"], event["location"]) == (3, "Midterm", "H-920")
    assert event["start_at"] == "2027-02-20T22:00:00Z"


async def test_edit_and_cancel_a_confirmed_event(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    body = {
        "type": "assignment",
        "title": "Assignment 3",
        "due_at": "2027-03-10T03:59:00Z",
        "all_day": True,
    }
    event = (await client.post("/api/academic-events", json=body, headers=csrf)).json()
    await assert_emitted("DeadlineConfirmed", academic_event_id=event["id"])
    url = f"/api/academic-events/{event['id']}"
    r = await client.patch(
        url, json={"title": "Assignment 3 (revised)", "weight_pct": "15"}, headers=csrf
    )
    assert (r.status_code, r.json()["version"]) == (200, 2)
    [changed] = await events_for("DeadlineChanged", event["id"])
    assert (changed.payload["source"], changed.payload["changes"]) == (
        "user",
        {"title": ["Assignment 3", "Assignment 3 (revised)"], "weight_pct": [None, "15.00"]},
    )
    assert (await client.patch(url, json={"title": "Assignment 3 (revised)"}, headers=csrf)).json()[
        "version"
    ] == 2
    assert (await client.delete(url, headers=csrf)).status_code == 204
    [cancelled] = await events_for("DeadlineCancelled", event["id"])
    assert (cancelled.payload["version"], cancelled.payload["source"]) == (3, "user")
    assert (
        await client.delete(url, headers=csrf)
    ).status_code == 204  # idempotent, no second event
    assert len(await events_for("DeadlineCancelled", event["id"])) == 1
    assert (await client.patch(url, json={"title": "x"}, headers=csrf)).status_code == 409
    assert event["id"] not in [e["id"] for e in (await client.get("/api/academic-events")).json()]
    cancelled_list = (
        await client.get("/api/academic-events", params={"status": "cancelled"})
    ).json()
    assert event["id"] in [e["id"] for e in cancelled_list]


async def test_invalid_input_and_atomic_decisions(
    client: httpx.AsyncClient, csrf: dict[str, str], fake_google: FakeGoogle
) -> None:
    base = {"type": "quiz", "title": "Quiz"}
    for bad in (
        {**base},  # no date
        {**base, "start_at": "2027-02-01T15:00:00Z", "end_at": "2027-02-01T14:00:00Z"},
        {**base, "due_at": "2027-02-01T15:00:00Z", "weight_pct": "101"},
        {**base, "due_at": "2027-02-01T15:00:00"},  # no offset
        {**base, "due_at": "2027-02-01T15:00:00Z", "timezone": "Mars/Base"},
    ):
        r = await client.post("/api/academic-events", json=bad, headers=csrf)
        assert (r.status_code, r.json()["code"]) == (422, "validation_error"), bad
    capture_id, (first, second) = await capture_with(
        client,
        {"type": "quiz", "title": "Quiz 4", "start_at": at("2027-03-01T15:00")},
        {"type": "quiz", "title": "Quiz 5", "start_at": at("2027-03-08T15:00")},
    )
    url = f"/api/captures/{capture_id}/confirm"
    bad_batch = [
        {"candidate_id": first, "action": "confirm"},
        {"candidate_id": second, "action": "confirm", "fields": {"end_at": "2027-03-08T14:00:00Z"}},
    ]
    r = await client.post(url, json={"decisions": bad_batch}, headers=csrf)
    assert r.status_code == 422
    assert await events_for("DeadlineConfirmed", first) == []  # the valid one was rolled back too
    for body in (
        {"decisions": [{"candidate_id": first, "action": "merge"}]},
        {"decisions": [{"candidate_id": first, "action": "reject"}] * 2},
        {"decisions": []},
    ):
        assert (await client.post(url, json=body, headers=csrf)).status_code == 422
    async with new_client() as other:
        other_csrf = {"x-csrf-token": await sign_in_other(other, fake_google)}
        r = await other.post(
            url,
            json={"decisions": [{"candidate_id": first, "action": "reject"}]},
            headers=other_csrf,
        )
        assert r.status_code == 404
        assert (
            await other.patch(
                f"/api/academic-events/{first}", json={"title": "x"}, headers=other_csrf
            )
        ).status_code == 404


async def test_semester_overview_groups_by_week_and_course(
    client: httpx.AsyncClient, csrf: dict[str, str]
) -> None:
    soen = (
        await client.post(
            "/api/courses", json={"code": "SOEN 6441", "term": "2027-winter"}, headers=csrf
        )
    ).json()
    comp = (
        await client.post(
            "/api/courses", json={"code": "COMP 6231", "term": "2027-winter"}, headers=csrf
        )
    ).json()
    for body in (
        {
            "type": "assignment",
            "title": "A1",
            "due_at": "2027-01-16T04:59:00Z",
            "weight_pct": "10",
            "course_id": soen["id"],
        },
        {
            "type": "midterm",
            "title": "Midterm",
            "start_at": "2027-02-20T23:00:00Z",
            "weight_pct": "25",
            "course_id": soen["id"],
        },
        {
            "type": "quiz",
            "title": "Quiz 1",
            "start_at": "2027-01-14T15:00:00Z",
            "weight_pct": "5",
            "course_id": comp["id"],
        },
        {"type": "deadline", "title": "Co-op form", "due_at": "2027-02-02T04:59:00Z"},
        {
            "type": "exam",
            "title": "Summer exam",
            "start_at": "2027-05-05T13:00:00Z",
            "course_id": soen["id"],
        },
    ):
        assert (
            await client.post("/api/academic-events", json=body, headers=csrf)
        ).status_code == 201
    overview = (await client.get("/api/semester-overview", params={"term": "2027-winter"})).json()
    assert (overview["starts_on"], overview["ends_on"], overview["timezone"]) == (
        "2027-01-01",
        "2027-04-30",
        "America/Toronto",
    )
    weeks = {w["number"]: w for w in overview["weeks"]}
    assert weeks[3]["starts_on"] == "2027-01-11"  # 2027-01-01 is a Friday: week 1 starts 2026-12-28
    assert [(c["code"], [e["title"] for e in c["events"]]) for c in weeks[3]["courses"]] == [
        ("COMP 6231", ["Quiz 1"]),
        ("SOEN 6441", ["A1"]),
    ]
    assert [c["code"] for c in weeks[6]["courses"]] == [
        None
    ]  # the course-less deadline, 2027-02-01 local
    totals = {c["code"]: c["weight_pct"] for c in overview["courses"]}
    assert totals == {"SOEN 6441": "35.00", "COMP 6231": "5.00", None: "0.00"}
    titles = [e["title"] for w in overview["weeks"] for c in w["courses"] for e in c["events"]]
    assert "Summer exam" not in titles
    assert (
        await client.get("/api/semester-overview", params={"term": "2027-spring"})
    ).status_code == 422


async def test_list_filters(client: httpx.AsyncClient, csrf: dict[str, str]) -> None:
    course = (
        await client.post(
            "/api/courses", json={"code": "SOEN 6011", "term": "2027-winter"}, headers=csrf
        )
    ).json()
    for body in (
        {
            "type": "quiz",
            "title": "Q1",
            "start_at": "2027-01-10T15:00:00Z",
            "course_id": course["id"],
        },
        {
            "type": "lab",
            "title": "L1",
            "start_at": "2027-01-20T15:00:00Z",
            "course_id": course["id"],
        },
        {"type": "quiz", "title": "Q2", "start_at": "2027-02-10T15:00:00Z"},
    ):
        await client.post("/api/academic-events", json=body, headers=csrf)

    async def titles(**params: str) -> list[str]:
        return [
            e["title"] for e in (await client.get("/api/academic-events", params=params)).json()
        ]

    assert await titles() == ["Q1", "L1", "Q2"]
    assert await titles(type="quiz") == ["Q1", "Q2"]
    assert await titles(course_id=course["id"]) == ["Q1", "L1"]
    assert await titles(**{"from": "2027-01-15T00:00:00Z", "to": "2027-02-10T15:00:00Z"}) == ["L1"]
    async with transaction() as db:
        count = await db.scalar(
            select(func.count()).select_from(AcademicEvent).where(AcademicEvent.title == "Q1")
        )
    assert count == 1
