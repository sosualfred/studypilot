"""Deterministic post-processing of extracted candidates: timezones, UTC times, fingerprints
(ALGORITHMS.md 1 and 8)."""

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from studypilot.capture.ai_schemas import AcademicEventCandidate
from studypilot.core.time import local_to_utc

EASTERN = "America/Toronto"
ABBREVIATIONS = {"est": EASTERN, "edt": EASTERN, "et": EASTERN, "eastern": EASTERN}
DEFAULT_DURATION = {
    "exam": timedelta(hours=3),
    "midterm": timedelta(hours=2),
    "quiz": timedelta(hours=1),
}
STOPWORDS = frozenset({"the", "a", "an", "due", "deadline", "submission", "submit"})
END_OF_DAY = time(23, 59)


def resolve_timezone(text: str | None, *, course_tz: str | None, user_tz: str) -> str:
    """An IANA zone named in the source, then a known abbreviation, then the course's
    institution zone, then the user's zone."""
    written = (text or "").strip()
    if "/" in written:
        try:
            ZoneInfo(written)
            return written
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return ABBREVIATIONS.get(written.lower()) or course_tz or user_tz


@dataclass
class EventTimes:
    start_at: datetime | None = None
    end_at: datetime | None = None
    due_at: datetime | None = None
    all_day: bool = False
    confidence: dict[str, float] = field(default_factory=dict[str, float])
    notes: list[str] = field(default_factory=list[str])


def event_times(candidate: AcademicEventCandidate, tz: str) -> EventTimes:
    """UTC times for a candidate's local wall times in `tz`."""
    out = EventTimes(confidence=dict(candidate.field_confidence))

    def to_utc(local: datetime, label: str) -> datetime:
        utc, shifted = local_to_utc(local, tz)
        if shifted:
            out.notes.append(f"{label} time skipped by the clock change, moved one hour later")
        return utc

    if candidate.due_local is not None:
        local = candidate.due_local
        if candidate.date_only:
            local, out.all_day = datetime.combine(local.date(), END_OF_DAY), True
        elif local.time() == time(0, 0):  # "midnight" means the end of the stated day
            local = datetime.combine(local.date(), END_OF_DAY)
            out.confidence["due"] = round(max(out.confidence.get("due", 1.0) - 0.2, 0.0), 2)
        out.due_at = to_utc(local, "Due")
    if candidate.start_local is not None:
        if candidate.date_only:  # a day, no time: an all-day event
            out.all_day = True
            out.start_at = to_utc(
                datetime.combine(candidate.start_local.date(), time(0, 0)), "Start"
            )
        else:
            out.start_at = to_utc(candidate.start_local, "Start")
            if candidate.end_local is not None:
                out.end_at = to_utc(candidate.end_local, "End")
            elif candidate.type in DEFAULT_DURATION:
                out.end_at = out.start_at + DEFAULT_DURATION[candidate.type]
                out.confidence["end"] = 0.3
    return out


def course_key(code: str | None) -> str:
    return re.sub(r"\s+", "", code).upper() if code else "_"


# A course code as Concordia writes it ("SOEN 6431", "COMP 248"). Uppercase, so "Fall 2026" is not.
COURSE_CODE = re.compile(r"\b[A-Z]{3,4} ?-?\d{3,4}\b")


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).upper()


def names_other_course(code: str, hint: str | None, known_codes: Iterable[str]) -> bool:
    """Whether a candidate's course hint points away from the course `code`: it names another
    known course, or any other course code. No hint, or one without a code, does not."""
    # ponytail: titles are not compared, so a hint naming another course only by title stays.
    if not hint:
        return False
    text = _squash(hint)
    if _squash(code) in text:
        return False
    return COURSE_CODE.search(hint) is not None or any(
        c and c in text for c in map(_squash, known_codes)
    )


def title_key(title: str, course_code: str | None) -> str:
    """Lowercase words without punctuation, stopwords or course-code tokens."""
    code_tokens = set(re.findall(r"[^\W_]+", (course_code or "").lower()))
    if code_tokens:
        code_tokens.add("".join(sorted(code_tokens, key=(course_code or "").lower().find)))
    words = re.findall(r"[^\W_]+", title.lower())
    return " ".join(w for w in words if w not in STOPWORDS and w not in code_tokens)


def fingerprint_input(course_code: str | None, event_type: str, title: str, day: date) -> str:
    return (
        f"{course_key(course_code)}|{event_type}|{title_key(title, course_code)}|{day.isoformat()}"
    )


def fingerprint(course_code: str | None, event_type: str, title: str, day: date) -> str:
    return hashlib.sha256(
        fingerprint_input(course_code, event_type, title, day).encode()
    ).hexdigest()


def local_day(when: datetime, tz: str) -> date:
    return when.astimezone(ZoneInfo(tz)).date()
