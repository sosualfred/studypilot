from datetime import UTC, datetime

import pytest

from studypilot.core.time import local_to_utc

TZ = "America/Toronto"


@pytest.mark.parametrize(
    ("local", "expected", "shifted"),
    [
        ("2027-03-08T19:00", "2027-03-09T00:00", False),  # EST, before the March 14 change
        ("2027-04-20T09:00", "2027-04-20T13:00", False),  # EDT
        ("2026-11-02T10:00", "2026-11-02T15:00", False),  # EST, after the November 1 change
        ("2027-03-14T02:30", "2027-03-14T07:30", True),  # nonexistent, shifted to 03:30 EDT
        ("2027-02-14T23:59", "2027-02-15T04:59", False),  # date-only due date at 23:59 EST
        ("2026-11-01T01:30", "2026-11-01T05:30", False),  # ambiguous, first occurrence (EDT)
    ],
)
def test_local_to_utc_golden_cases(local: str, expected: str, shifted: bool) -> None:
    utc, was_shifted = local_to_utc(datetime.fromisoformat(local), TZ)
    assert utc == datetime.fromisoformat(expected).replace(tzinfo=UTC)
    assert was_shifted is shifted
