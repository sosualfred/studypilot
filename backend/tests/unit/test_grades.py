"""Grade calculation and projection, with the golden cases (ALGORITHMS.md 2)."""

from decimal import Decimal
from fractions import Fraction

import pytest

from studypilot.courses.grades import (
    Component,
    Need,
    letter_for,
    need_on,
    need_on_remaining,
    projected_total,
    summarize,
)
from studypilot.courses.schemas import LetterCutoff, NeedStatus, RoundingRule


def comp(
    weight: int, n: int = 1, k: int = 0, results: tuple[str, ...] = (), bonus: bool = False
) -> Component:
    return Component(
        weight=Decimal(weight),
        item_count=n,
        drop_lowest=k,
        is_bonus=bonus,
        results=tuple(Fraction(r) for r in results),
    )


GOLDEN_A = summarize([comp(30, n=3, results=("0.8", "0.9")), comp(30, results=("0.7",)), comp(40)])
CONCORDIA = [
    LetterCutoff(letter=letter, min_pct=Decimal(pct))
    for letter, pct in [("A+", 90), ("A", 85), ("A-", 80), ("B+", 77), ("B", 73), ("F", 0)]
]


def test_golden_case_a() -> None:
    s = GOLDEN_A
    assert (s.locked_in, s.graded_weight, s.remaining_weight) == (38, 50, 50)
    assert s.current_average == Fraction("0.76")
    assert need_on_remaining(s, Fraction(80)) == Need(NeedStatus.reachable, Fraction("0.84"))
    # On the final, with A3 assumed at the assignments' current 85%: (80 - 38 - 8.5) / 40
    assert need_on(s, 2, Fraction(80), "current") == Need(NeedStatus.reachable, Fraction("0.8375"))
    assert s.max_total == 88
    assert need_on_remaining(s, Fraction(90)) == Need(NeedStatus.not_reachable, Fraction("1.04"))


def test_golden_case_b_drops_the_lowest_only_once_enough_items_are_graded() -> None:
    three = summarize([comp(20, n=5, k=1, results=("0.6", "1", "0.8"))]).standings[0]
    assert (three.counted, three.average, three.graded_fraction, three.points) == (
        3,
        Fraction("0.8"),
        Fraction(3, 4),
        12,
    )
    five = summarize([comp(20, n=5, k=1, results=("0.6", "1", "0.8", "0.9", "0.7"))])
    s = five.standings[0]
    assert (s.counted, s.average, s.graded_fraction, s.points) == (4, Fraction("0.85"), 1, 17)


def test_assumptions_for_the_other_remaining_work() -> None:
    perfect = need_on(GOLDEN_A, 2, Fraction(80), "perfect")
    assert perfect == Need(NeedStatus.reachable, Fraction("0.8"))
    custom = need_on(GOLDEN_A, 2, Fraction(80), Fraction("0.5"))
    assert custom == Need(NeedStatus.reachable, Fraction("0.925"))


def test_current_needs_something_graded() -> None:
    fresh = summarize([comp(60), comp(40)])
    assert fresh.current_average is None
    assert need_on(fresh, 1, Fraction(80), "current") is None
    assert projected_total(fresh, "current") is None
    assert need_on(fresh, 1, Fraction(80), "perfect") == Need(NeedStatus.reachable, Fraction("0.5"))


def test_a_target_already_met_is_secured() -> None:
    s = summarize([comp(60, results=("1",)), comp(40)])
    assert need_on_remaining(s, Fraction(50)) == Need(NeedStatus.secured, None)
    assert need_on(s, 1, Fraction(50), "current") == Need(NeedStatus.secured, None)


def test_with_nothing_remaining_only_the_total_counts() -> None:
    s = summarize([comp(100, results=("0.79",))])
    assert need_on_remaining(s, Fraction(80)) == Need(NeedStatus.not_reachable, None)
    assert need_on_remaining(s, Fraction(70)) == Need(NeedStatus.secured, None)


def test_exact_arithmetic_keeps_a_target_of_exactly_the_maximum_reachable() -> None:
    """In Decimal, 30 * (1/3) is 9.999...; the target would read as just out of reach."""
    s = summarize([comp(30, n=3, results=("1",)), comp(70, results=("1",))])
    assert need_on_remaining(s, Fraction(100)) == Need(NeedStatus.reachable, Fraction(1))


def test_bonus_adds_to_the_total_which_is_capped_at_100() -> None:
    s = summarize([comp(100, results=("0.98",)), comp(5, results=("1",), bonus=True)])
    assert (s.locked_in, s.bonus, s.max_total) == (98, 5, 100)
    assert projected_total(s, "current") == 100


def test_projected_total_and_letter_follow_the_rounding_rule() -> None:
    assert projected_total(GOLDEN_A, "current") == Fraction("76.9")  # 38 + 10*0.85 + 40*0.76
    assert letter_for(Fraction("76.9"), CONCORDIA, RoundingRule.none) == "B"
    assert letter_for(Fraction("76.9"), CONCORDIA, RoundingRule.nearest_int) == "B+"


@pytest.mark.parametrize(
    ("total", "rule", "letter"),
    [
        ("79.5", RoundingRule.none, "B+"),
        ("79.5", RoundingRule.nearest_int, "A-"),
        ("79.94", RoundingRule.half_up_1dp, "B+"),
        ("79.95", RoundingRule.half_up_1dp, "A-"),
        ("100", RoundingRule.none, "A+"),
    ],
)
def test_letters(total: str, rule: RoundingRule, letter: str) -> None:
    assert letter_for(Fraction(total), CONCORDIA, rule) == letter
