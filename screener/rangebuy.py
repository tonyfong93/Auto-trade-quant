"""Buy setup at Fib 0.786 of today's range after repeated tests of its edges.

Fib levels run from today's low (0) to today's high (1). The gap from
yesterday's close does not matter.
"""

BUY, TARGET, STOP = 0.786, 1.618, 0.2
LEAVE = 0.25


def count_touches(distances, zone):
    """Count visits within zone of an edge; distances are fractions of the range.

    Price must move at least LEAVE away before the next visit counts.
    """
    touches, away = 0, True
    for distance in distances:
        if distance <= zone and away:
            touches, away = touches + 1, False
        elif distance >= LEAVE:
            away = True
    return touches


def range_setup(highs, lows, settings):
    """Levels and touch counts from the candles closed so far."""
    top, bottom = max(highs), min(lows)
    size = top - bottom
    zone = settings.touch_zone_pct / 100.0
    high_touches = count_touches([(top - high) / size for high in highs], zone) if size else 0
    low_touches = count_touches([(low - bottom) / size for low in lows], zone) if size else 0
    return {
        "day_high": top,
        "day_low": bottom,
        "high_touches": high_touches,
        "low_touches": low_touches,
        "ready": len(highs) >= settings.min_candles
        and max(high_touches, low_touches) >= settings.min_touches,
        "buy": bottom + size * BUY,
        "target": bottom + size * TARGET,
        "stop": bottom + size * STOP,
        "fill": None,
        "fill_price": None,
    }


def find_range_buy(today, settings, end=None):
    """Return the setup, frozen at the first candle that reaches the buy point.

    Each candle is checked against levels from the candles before it. fill is
    that candle's position, or None. Candles from position end on cannot fill.
    """
    opens, highs, lows, closes = (
        today[name].astype(float).tolist() for name in ("Open", "High", "Low", "Close")
    )
    for i in range(settings.min_candles, len(today) if end is None else end):
        setup = range_setup(highs[:i], lows[:i], settings)
        if not setup["ready"]:
            continue
        buy = setup["buy"]
        if (closes[i - 1] - buy) * (opens[i] - buy) < 0:
            price = opens[i]  # jumped across the level between candles
        elif lows[i] <= buy <= highs[i]:
            price = buy
        else:
            continue
        if setup["stop"] < price < setup["target"]:
            return setup | {"fill": i, "fill_price": price}
    return range_setup(highs, lows, settings)
