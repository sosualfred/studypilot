"""Google event IDs and bodies for mirrored deadlines (INTEGRATIONS.md 2.2 and 2.3)."""

import re
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from studypilot.calendar.mirror import deadline_body, google_event_id
from studypilot.capture.service import MirrorItem

EVENT = UUID("0193b3a0-0000-7000-8000-000000000001")


def item(**fields: object) -> MirrorItem:
    base: dict[str, object] = {
        "id": EVENT,
        "confirmed": True,
        "version": 3,
        "type": "midterm",
        "title": "Midterm",
        "course_code": "SOEN 6441",
        "start_at": None,
        "end_at": None,
        "due_at": None,
        "all_day": False,
        "timezone": "America/Toronto",
        "location": None,
        "weight_pct": None,
        "calendar_mirror": True,
        "gcal_event_id": None,
    }
    return MirrorItem(**(base | fields))  # pyright: ignore[reportArgumentType]


def test_event_ids_are_27_base32hex_characters() -> None:
    gid = google_event_id(EVENT)
    assert len(gid) == 27
    assert re.fullmatch(r"d[0-9a-v]{26}", gid)
    assert google_event_id(EVENT) == gid


def test_timed_events_block_time_with_two_reminders() -> None:
    body = deadline_body(
        item(
            start_at=datetime(2027, 2, 20, 23, tzinfo=UTC),
            end_at=datetime(2027, 2, 21, 1, tzinfo=UTC),
            location="H-110",
            weight_pct=Decimal("25.00"),
        ),
        "https://study.example.test/",
    )
    assert body["summary"] == "Midterm: Midterm (SOEN 6441)"
    assert body["start"] == {"dateTime": "2027-02-20T18:00:00-05:00", "timeZone": "America/Toronto"}
    assert body["end"]["dateTime"] == "2027-02-20T20:00:00-05:00"
    assert (body["transparency"], body["location"]) == ("opaque", "H-110")
    assert body["reminders"] == {
        "useDefault": False,
        "overrides": [{"method": "popup", "minutes": 1440}, {"method": "popup", "minutes": 60}],
    }
    assert body["description"] == f"Weight: 25%\nhttps://study.example.test/plan?event={EVENT}"
    assert body["extendedProperties"]["private"] == {
        "sp_kind": "deadline",
        "sp_id": str(EVENT),
        "sp_version": "3",
    }
    assert body["id"] == google_event_id(EVENT)


def test_due_items_end_at_the_due_time_and_do_not_block() -> None:
    body = deadline_body(
        item(
            type="assignment", title="Assignment 2", due_at=datetime(2027, 2, 15, 4, 59, tzinfo=UTC)
        ),
        "https://x",
    )
    assert body["summary"] == "Due: Assignment 2 (SOEN 6441)"
    assert (body["start"]["dateTime"], body["end"]["dateTime"]) == (
        "2027-02-14T23:29:00-05:00",
        "2027-02-14T23:59:00-05:00",
    )
    assert body["transparency"] == "transparent"
    assert [o["minutes"] for o in body["reminders"]["overrides"]] == [1440, 120]


def test_all_day_items_use_dates() -> None:
    body = deadline_body(
        item(
            type="deadline",
            title="Drop date",
            course_code=None,
            all_day=True,
            due_at=datetime(2027, 2, 15, 4, 59, tzinfo=UTC),
        ),
        "https://x",
    )
    assert body["summary"] == "Due: Drop date"
    assert (body["start"], body["end"]) == ({"date": "2027-02-14"}, {"date": "2027-02-15"})
    assert [o["minutes"] for o in body["reminders"]["overrides"]] == [1440]
