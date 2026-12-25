"""Swing (zigzag) detection and level-test counting on price bars."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Pivot:
    index: int
    price: float
    kind: str  # "high" or "low"


def zigzag(highs, lows, reversal_pct):
    """Return confirmed alternating swing pivots.

    A swing high is confirmed once price falls reversal_pct below it, and a
    swing low once price rises reversal_pct above it. The leg still in
    progress at the end of the data is not reported, and neither is a turn on
    the very first bar, because the move into it is unknown.
    """
    highs = [float(value) for value in highs]
    lows = [float(value) for value in lows]
    if not highs:
        return []
    ratio = reversal_pct / 100.0
    pivots = []
    trend = None
    max_i = min_i = 0

    for i in range(1, len(highs)):
        if trend is None:
            if highs[i] > highs[max_i]:
                max_i = i
            if lows[i] < lows[min_i]:
                min_i = i
            if min_i < i and highs[i] >= lows[min_i] * (1 + ratio):
                pivots.append(Pivot(min_i, lows[min_i], "low"))
                trend, max_i = "up", i
            elif max_i < i and lows[i] <= highs[max_i] * (1 - ratio):
                pivots.append(Pivot(max_i, highs[max_i], "high"))
                trend, min_i = "down", i
        elif trend == "up":
            if highs[i] > highs[max_i]:
                max_i = i
            elif lows[i] <= highs[max_i] * (1 - ratio):
                pivots.append(Pivot(max_i, highs[max_i], "high"))
                trend, min_i = "down", i
        else:
            if lows[i] < lows[min_i]:
                min_i = i
            elif highs[i] >= lows[min_i] * (1 + ratio):
                pivots.append(Pivot(min_i, lows[min_i], "low"))
                trend, max_i = "up", i
    return [pivot for pivot in pivots if pivot.index > 0]


def count_tests(pivots, kind, level, tolerance_pct):
    """Count pivots of the given kind that turned within tolerance of level."""
    if not level:
        return 0
    band = abs(level) * tolerance_pct / 100.0
    return sum(
        1 for pivot in pivots if pivot.kind == kind and abs(pivot.price - level) <= band
    )
