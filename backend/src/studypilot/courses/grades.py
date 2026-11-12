"""Grade calculation and projection (ALGORITHMS.md 2). Pure functions.

Weights, totals and targets are percents of the course (30 means 30%). Results, averages and
needed scores are fractions of an item's maximum (0.85 means 85%). The math is exact: rational
numbers in, rational numbers out. Decimal could not hold 1/3 of a component, and a target of
exactly the maximum would read as out of reach. Callers convert to Decimal for display.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Literal

from studypilot.courses.schemas import LetterCutoff, NeedStatus, RoundingRule

type Assume = Literal["current", "perfect"] | Fraction  # a Fraction is a custom average


@dataclass(frozen=True)
class Component:
    weight: Decimal | Fraction  # percent of the course
    item_count: int = 1
    drop_lowest: int = 0
    is_bonus: bool = False
    results: Sequence[Fraction] = ()  # score / max_score of each graded item


@dataclass(frozen=True)
class Standing:
    """One component: `graded` items (m), `counted` (c), average a, graded fraction g and the
    points it has locked in (w * g * a)."""

    weight: Fraction
    is_bonus: bool
    graded: int
    counted: int
    average: Fraction | None  # None until something is graded
    graded_fraction: Fraction
    points: Fraction

    @property
    def remaining(self) -> Fraction:
        return self.weight * (1 - self.graded_fraction)


@dataclass(frozen=True)
class Summary:
    standings: tuple[Standing, ...]
    locked_in: Fraction  # L, non-bonus
    bonus: Fraction  # B
    graded_weight: Fraction  # Wg
    remaining_weight: Fraction  # Wr

    @property
    def current_average(self) -> Fraction | None:
        """A = L / Wg."""
        return self.locked_in / self.graded_weight if self.graded_weight else None

    @property
    def max_total(self) -> Fraction:
        return min(Fraction(100), self.locked_in + self.bonus + self.remaining_weight)


@dataclass(frozen=True)
class Need:
    status: NeedStatus
    needed: Fraction | None  # the average needed; None when secured or nothing remains


def _standing(c: Component) -> Standing:
    countable = c.item_count - c.drop_lowest
    best = sorted(c.results, reverse=True)[:countable]
    weight = Fraction(c.weight)
    graded_fraction = Fraction(len(best), countable)
    return Standing(
        weight=weight,
        is_bonus=c.is_bonus,
        graded=len(c.results),
        counted=len(best),
        average=sum(best, Fraction()) / len(best) if best else None,
        graded_fraction=graded_fraction,
        points=weight * sum(best, Fraction()) / countable,  # w * g * a without dividing twice
    )


def summarize(components: Sequence[Component]) -> Summary:
    standings = tuple(_standing(c) for c in components)
    course = [s for s in standings if not s.is_bonus]
    return Summary(
        standings=standings,
        locked_in=sum((s.points for s in course), Fraction()),
        bonus=sum((s.points for s in standings if s.is_bonus), Fraction()),
        graded_weight=sum((s.weight * s.graded_fraction for s in course), Fraction()),
        remaining_weight=sum((s.remaining for s in course), Fraction()),
    )


def _need(target: Fraction, have: Fraction, open_weight: Fraction) -> Need:
    """The average needed on `open_weight` points to reach `target` from `have`."""
    if have >= target:
        return Need(NeedStatus.secured, None)
    if not open_weight:
        return Need(NeedStatus.not_reachable, None)
    x = (target - have) / open_weight
    return Need(NeedStatus.reachable if x <= 1 else NeedStatus.not_reachable, x)


def need_on_remaining(s: Summary, target: Fraction) -> Need:
    """x = (T - L - B) / Wr: the average needed on all remaining work."""
    return _need(target, s.locked_in + s.bonus, s.remaining_weight)


def _assumed(s: Summary, standing: Standing, assume: Assume) -> Fraction | None:
    if assume == "perfect":
        return Fraction(1)
    if assume == "current":
        return standing.average if standing.average is not None else s.current_average
    return assume


def expected_rest(s: Summary, assume: Assume, skip: int | None = None) -> Fraction | None:
    """Points the remaining non-bonus work adds at the assumed averages; None when "current" is
    needed and nothing is graded yet."""
    total = Fraction()
    for i, standing in enumerate(s.standings):
        if i == skip or standing.is_bonus or not standing.remaining:
            continue
        average = _assumed(s, standing, assume)
        if average is None:
            return None
        total += standing.remaining * average
    return total


def need_on(s: Summary, index: int, target: Fraction, assume: Assume) -> Need | None:
    """The average needed on component `index` (usually the final), with every other remaining
    component at its assumed average. None when the assumption needs a current average and
    nothing is graded."""
    rest = expected_rest(s, assume, skip=index)
    if rest is None:
        return None
    return _need(target, s.locked_in + s.bonus + rest, s.standings[index].remaining)


def projected_total(s: Summary, assume: Assume) -> Fraction | None:
    """The total if all remaining work lands at the assumed averages, capped at 100."""
    rest = expected_rest(s, assume)
    return None if rest is None else min(Fraction(100), s.locked_in + s.bonus + rest)


def rounded(total: Fraction, rule: RoundingRule) -> Fraction:
    """Half up, exactly (totals are never negative)."""
    match rule:
        case RoundingRule.none:
            return total
        case RoundingRule.nearest_int:
            return Fraction(math.floor(total + Fraction(1, 2)))
        case RoundingRule.half_up_1dp:
            return Fraction(math.floor(total * 10 + Fraction(1, 2)), 10)


def letter_for(total: Fraction, cutoffs: Sequence[LetterCutoff], rule: RoundingRule) -> str | None:
    """The highest cutoff the total, rounded per the course rule, reaches."""
    total = rounded(total, rule)
    reached = [c for c in cutoffs if total >= Fraction(c.min_pct)]
    return max(reached, key=lambda c: c.min_pct).letter if reached else None


def two_dp(value: Fraction) -> Decimal:
    """For display: 2 decimals, half up."""
    exact = Decimal(value.numerator) / Decimal(value.denominator)
    return exact.quantize(Decimal("0.01"), ROUND_HALF_UP)
