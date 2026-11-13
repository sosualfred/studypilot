"""Which passages of a course material go to the deadline extractor (M-21)."""

import pytest

from studypilot.capture.inputs import MATERIAL_CHARS, dated_passages


@pytest.mark.parametrize(
    "text",
    [
        "Assignment 3 is due Nov 17.",
        "Midterm: 17th of October",
        "Quiz on 2026-11-20",
        "Submit by 17/11/2026",
    ],
)
def test_a_dated_assessment_passes(text: str) -> None:
    assert dated_passages([([], text)]) == text


@pytest.mark.parametrize(
    "text",
    [
        "Due next Friday.",  # relative: needs the lecture's date
        "JUnit 5 runs the tests.",
        "Published Nov 3, 2025.",  # a date, but no assessment
        "Worth 10 marks.",
    ],
)
def test_undated_or_unassessed_text_does_not(text: str) -> None:
    assert dated_passages([([], text)]) == ""


def test_passages_keep_their_headings_and_stop_at_the_cap() -> None:
    chunk = "Lab 2 report due Oct 3. " + "x" * 6000
    out = dated_passages([(["Labs", "Lab 2"], chunk)] * 5)
    assert out.startswith("Labs > Lab 2\nLab 2 report due Oct 3.")
    assert len(out) <= MATERIAL_CHARS
