"""Credit runway (ALGORITHMS.md 17): months left at the last 30 days' spend."""

from decimal import Decimal

from studypilot.ai.usage import runway


def test_runway_is_what_remains_over_the_last_30_days_spend() -> None:
    assert runway(Decimal(80), Decimal(10)) == Decimal("8.0")
    assert runway(Decimal(120), Decimal(10)) == Decimal("12.0")


def test_runway_rounds_down_to_a_tenth() -> None:
    assert str(runway(Decimal("89.99"), Decimal(10))) == "8.9"


def test_no_spend_or_more_than_12_months_is_none() -> None:
    assert runway(Decimal(80), Decimal(0)) is None
    assert runway(Decimal(80), Decimal("6.66")) is None  # 12.01 months


def test_used_up_credit_has_no_runway() -> None:
    assert str(runway(Decimal(0), Decimal(10))) == "0.0"
    assert str(runway(Decimal(-5), Decimal(0))) == "0.0"
