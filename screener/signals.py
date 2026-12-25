"""Turn price bars and an options chain into one screener row."""

from dataclasses import dataclass

from . import options
from .swings import count_tests, zigzag

RULES = ("rule_breakout_tests", "rule_wall_tests", "rule_delta", "rule_washes")


@dataclass(frozen=True)
class Settings:
    lookback: int = 120
    reversal_pct: float = 5.0
    tolerance_pct: float = 2.0
    tests_min: int = 3
    tests_max: int = 5
    washes_min: int = 3
    washes_max: int = 4
    dex_ratio_min: float = 0.3
    flip_warn_pct: float = 3.0


def evaluate(prices, chain, settings=Settings()):
    """Score one ticker.

    prices: DataFrame with High, Low, Close columns, oldest bar first.
    chain: options chain (see screener.options) or None if unavailable.
    """
    window = prices.tail(settings.lookback)
    close = float(window["Close"].iloc[-1])
    pivots = zigzag(window["High"], window["Low"], settings.reversal_pct)
    swing_highs = [pivot.price for pivot in pivots if pivot.kind == "high"]

    window_high = float(window["High"].max())
    window_low = float(window["Low"].min())
    resistance = max(swing_highs) if swing_highs else None

    row = {
        "close": close,
        "resistance": resistance,
        "resistance_tests": 0,
        "breakout": False,
        "fib_1618": None,
        "fib_2618": None,
        "washes": 0,
        "call_wall": None,
        "wall_tests": None,
        "net_dex": None,
        "dex_ratio": None,
        "net_gex": None,
        "gamma_flip": None,
        "flip_distance_pct": None,
        "squeeze_risk": None,
    }

    # Rule 1: resistance turned price back 3-5 times.
    if resistance is not None:
        row["resistance_tests"] = count_tests(
            pivots, "high", resistance, settings.tolerance_pct
        )
        row["breakout"] = close > resistance
        # Rule 2: Fibonacci extensions of the base (window low to resistance).
        base = resistance - window_low
        row["fib_1618"] = window_low + base * 1.618
        row["fib_2618"] = window_low + base * 2.618

    # Rule 7: swing lows in the lower half of the range count as washes.
    midpoint = (window_high + window_low) / 2.0
    row["washes"] = sum(
        1 for pivot in pivots if pivot.kind == "low" and pivot.price <= midpoint
    )

    if chain is not None and len(chain):
        summary = options.summarize(chain, close)
        for key in ("call_wall", "net_dex", "dex_ratio", "net_gex", "gamma_flip"):
            row[key] = summary[key]
        # Rule 3: price turned back at the largest call-gamma strike 3-5 times.
        row["wall_tests"] = count_tests(
            pivots, "high", summary["call_wall"], settings.tolerance_pct
        )
        # Rule 5: near the gamma-zero level, or already in negative gamma.
        near_flip = False
        if summary["gamma_flip"] is not None:
            distance = (close - summary["gamma_flip"]) / close * 100.0
            row["flip_distance_pct"] = distance
            near_flip = abs(distance) <= settings.flip_warn_pct
        row["squeeze_risk"] = near_flip or summary["net_gex"] < 0

    def in_range(count):
        return settings.tests_min <= count <= settings.tests_max

    row["rule_breakout_tests"] = in_range(row["resistance_tests"])
    row["rule_wall_tests"] = row["wall_tests"] is not None and in_range(row["wall_tests"])
    # Rule 4: large positive delta exposure.
    row["rule_delta"] = (
        row["dex_ratio"] is not None
        and row["net_dex"] > 0
        and row["dex_ratio"] >= settings.dex_ratio_min
    )
    row["rule_washes"] = settings.washes_min <= row["washes"] <= settings.washes_max
    row["score"] = sum(bool(row[rule]) for rule in RULES)
    row["pivots"] = pivots
    return row
