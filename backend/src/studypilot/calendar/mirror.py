"""Google event bodies for mirrored deadlines (INTEGRATIONS.md 2.2 and 2.3). Pure functions."""

import base64
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from studypilot.capture.service import MirrorItem

DUE_TYPES = frozenset({"assignment", "project", "deadline"})
TIMED_DEFAULT = timedelta(hours=1)  # a start with no end (exams get theirs at extraction)
DUE_BLOCK = timedelta(minutes=30)
DAY = 24 * 60


def google_event_id(event_id: UUID, kind: str = "d") -> str:
    """A client-chosen ID: kind prefix plus base32hex of the UUID, lowercase, 27 characters."""
    return kind + base64.b32hexencode(event_id.bytes).decode().rstrip("=").lower()


def _reminders(*minutes: int) -> dict[str, Any]:
    return {"useDefault": False, "overrides": [{"method": "popup", "minutes": m} for m in minutes]}


def deadline_body(item: MirrorItem, base_url: str) -> dict[str, Any]:
    """The full event body: all-day, due (a 30-minute block ending at the due time) or timed."""
    course = f" ({item.course_code})" if item.course_code else ""
    lines = [f"Weight: {item.weight_pct.normalize():f}%"] if item.weight_pct is not None else []
    lines.append(f"{base_url.rstrip('/')}/plan?event={item.id}")
    body: dict[str, Any] = {
        "id": google_event_id(item.id),
        "description": "\n".join(lines),
        "extendedProperties": {
            "private": {
                "sp_kind": "deadline",
                "sp_id": str(item.id),
                "sp_version": str(item.version),
            }
        },
    }
    zone = ZoneInfo(item.timezone)
    when = item.due_at or item.start_at
    if item.all_day and when is not None:
        day = when.astimezone(zone).date()
        body |= {
            "summary": f"Due: {item.title}{course}",
            "start": {"date": day.isoformat()},
            "end": {"date": (day + timedelta(days=1)).isoformat()},
            "transparency": "transparent",
            "reminders": _reminders(DAY),
        }
    elif item.due_at is not None and (item.type in DUE_TYPES or item.start_at is None):
        body |= {
            "summary": f"Due: {item.title}{course}",
            "start": _at(item.due_at - DUE_BLOCK, item.timezone),
            "end": _at(item.due_at, item.timezone),
            "transparency": "transparent",
            "reminders": _reminders(DAY, 120),
        }
    elif item.start_at is not None:
        body |= {
            "summary": f"{item.type.capitalize()}: {item.title}{course}",
            "start": _at(item.start_at, item.timezone),
            "end": _at(item.end_at or item.start_at + TIMED_DEFAULT, item.timezone),
            "transparency": "opaque",
            "reminders": _reminders(DAY, 60),
        }
    if item.location:
        body["location"] = item.location
    return body


def _at(when: datetime, tz: str) -> dict[str, str]:
    return {"dateTime": when.astimezone(ZoneInfo(tz)).isoformat(), "timeZone": tz}
