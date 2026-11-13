"""Candidate times and fingerprints (ALGORITHMS.md 1 and 8 golden cases)."""

from datetime import UTC, date, datetime

import pytest

from studypilot.capture.ai_schemas import AcademicEventCandidate
from studypilot.capture.normalize import (
    event_times,
    fingerprint,
    fingerprint_input,
    names_other_course,
    resolve_timezone,
    title_key,
)
from studypilot.core.refs import SourceRef

TZ = "America/Toronto"


def candidate(**fields: object) -> AcademicEventCandidate:
    return AcademicEventCandidate.model_validate(
        {"type": "exam", "title": "Final", "source": SourceRef(kind="text"), **fields}
    )


@pytest.mark.parametrize(
    ("local", "utc", "flagged"),
    [
        ("2027-03-08T19:00", datetime(2027, 3, 9, 0, 0, tzinfo=UTC), False),  # EST
        ("2027-04-20T09:00", datetime(2027, 4, 20, 13, 0, tzinfo=UTC), False),  # EDT
        ("2026-11-02T10:00", datetime(2026, 11, 2, 15, 0, tzinfo=UTC), False),  # EST again
        ("2027-03-14T02:30", datetime(2027, 3, 14, 7, 30, tzinfo=UTC), True),  # spring-forward gap
    ],
)
def test_start_times_golden_cases(local: str, utc: datetime, flagged: bool) -> None:
    times = event_times(candidate(start_local=local, end_local=None, type="lab"), TZ)
    assert times.start_at == utc
    assert bool(times.notes) is flagged


def test_due_date_without_time_is_all_day_at_23_59() -> None:
    times = event_times(
        candidate(type="assignment", due_local="2027-02-14T00:00", date_only=True), TZ
    )
    assert (times.due_at, times.all_day) == (datetime(2027, 2, 15, 4, 59, tzinfo=UTC), True)


def test_midnight_means_end_of_day_with_lower_confidence() -> None:
    times = event_times(
        candidate(type="assignment", due_local="2027-02-14T00:00", field_confidence={"due": 0.9}),
        TZ,
    )
    assert times.due_at == datetime(2027, 2, 15, 4, 59, tzinfo=UTC)
    assert times.confidence["due"] == 0.7
    assert not times.all_day


@pytest.mark.parametrize(("kind", "hours"), [("exam", 3), ("midterm", 2), ("quiz", 1)])
def test_default_exam_durations(kind: str, hours: int) -> None:
    times = event_times(candidate(type=kind, start_local="2027-04-20T09:00"), TZ)
    assert times.start_at is not None
    assert times.end_at is not None
    assert (times.end_at - times.start_at).total_seconds() == hours * 3600
    assert times.confidence["end"] == 0.3


def test_model_offsets_are_ignored() -> None:
    times = event_times(candidate(start_local="2027-04-20T09:00:00+00:00", type="lab"), TZ)
    assert times.start_at == datetime(2027, 4, 20, 13, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "course_tz", "expected"),
    [
        ("Europe/Paris", None, "Europe/Paris"),
        ("EST", "Asia/Tokyo", TZ),
        ("Eastern", None, TZ),
        (None, "America/Vancouver", "America/Vancouver"),
        ("PST?", None, "America/Halifax"),
    ],
)
def test_timezone_resolution(text: str | None, course_tz: str | None, expected: str) -> None:
    assert resolve_timezone(text, course_tz=course_tz, user_tz="America/Halifax") == expected


def test_fingerprint_golden_case() -> None:
    assert (
        fingerprint_input("SOEN 6441", "assignment", "Assignment 2 due!", date(2027, 2, 14))
        == "SOEN6441|assignment|assignment 2|2027-02-14"
    )
    assert fingerprint(
        "SOEN 6441", "assignment", "SOEN6441 Assignment 2", date(2027, 2, 14)
    ) == fingerprint("soen 6441", "assignment", "The assignment 2 submission", date(2027, 2, 14))
    assert title_key("Quiz 1", None) == "quiz 1"


@pytest.mark.parametrize(
    ("hint", "other"),
    [
        (None, False),  # no hint: the course page's course
        ("SOEN 6431", False),
        ("soen-6431 tutorial", False),
        ("Software maintenance (Fall 2026)", False),  # a title, and a term is not a code
        ("SOEN 6441", True),  # another of the student's courses
        ("COMP 6481", True),  # a course the student does not have
        ("Deliverable for SOEN6441", True),
    ],
)
def test_a_course_hint_names_another_course(hint: str | None, other: bool) -> None:
    assert names_other_course("SOEN 6431", hint, ["SOEN 6431", "SOEN 6441"]) is other
