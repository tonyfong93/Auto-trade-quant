"""Fib 0.786 setup on today's range after repeated tests of one of its edges.

Tests of the day high set up a long, with Fib levels from the low (0) to the
high (1). Tests of the day low set up a short, with the levels mirrored: from
the high (0) to the low (1). The gap from yesterday's close does not matter.
"""

ENTRY, TARGET, STOP = 0.786, 1.618, 0.2
LEAVE = 0.25
MIN_TARGET_PROFIT_PCT = 1.0  # 0.786 day-trade signal needs >1% to the 1.618 target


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
    """Side, levels and touch counts from the candles closed so far.

    The edge with more touches sets the side. It is None, without levels, until
    that edge has enough touches, and while both edges have the same number.
    """
    top, bottom = max(highs), min(lows)
    size = top - bottom
    zone = settings.touch_zone_pct / 100.0
    high_touches = count_touches([(top - high) / size for high in highs], zone) if size else 0
    low_touches = count_touches([(low - bottom) / size for low in lows], zone) if size else 0
    side = None
    if len(highs) >= settings.min_candles and max(high_touches, low_touches) >= settings.min_touches:
        if high_touches != low_touches:
            side = "long" if high_touches > low_touches else "short"

    def level(ratio):
        if side is None:
            return None
        return bottom + size * ratio if side == "long" else top - size * ratio

    return {
        "side": side,
        "day_high": top,
        "day_low": bottom,
        "high_touches": high_touches,
        "low_touches": low_touches,
        "entry": level(ENTRY),
        "target": level(TARGET),
        "stop": level(STOP),
        "fill": None,
        "fill_price": None,
    }


def find_range_trade(today, settings, end=None):
    """Return the setup, frozen at the first candle that reaches the entry.

    Each candle is checked against levels from the candles before it. fill is
    that candle's position, or None. Candles from position end on cannot fill.
    """
    opens, highs, lows, closes = (
        today[name].astype(float).tolist() for name in ("Open", "High", "Low", "Close")
    )
    for i in range(settings.min_candles, len(today) if end is None else end):
        setup = range_setup(highs[:i], lows[:i], settings)
        if setup["side"] is None:
            continue
        entry = setup["entry"]
        if (closes[i - 1] - entry) * (opens[i] - entry) < 0:
            price = opens[i]  # jumped across the level between candles
        elif lows[i] <= entry <= highs[i]:
            price = entry
        else:
            continue
        if min(setup["stop"], setup["target"]) < price < max(setup["stop"], setup["target"]):
            return setup | {"fill": i, "fill_price": price}
    return range_setup(highs, lows, settings)


def entry_price(setup):
    """Actual fill price once the entry is reached, otherwise the planned 0.786 entry."""
    return setup["fill_price"] if setup["fill"] is not None else setup["entry"]


def target_profit_pct(setup):
    """Gain from the actual fill (or planned entry) to the 1.618 target, in percent."""
    price = entry_price(setup)
    if setup["side"] is None or price is None or setup["target"] is None:
        return None
    sign = 1 if setup["side"] == "long" else -1
    return (setup["target"] - price) * sign / price * 100.0


def stop_loss_pct(setup):
    """Loss from the actual fill (or planned entry) to the 0.2 stop, in percent."""
    price = entry_price(setup)
    if setup["side"] is None or price is None or setup["stop"] is None:
        return None
    sign = 1 if setup["side"] == "long" else -1
    return (setup["stop"] - price) * sign / price * 100.0


def meets_target_minimum(setup):
    """Whether the 1.618 target is more than 1% beyond the fill or planned entry."""
    profit = target_profit_pct(setup)
    return profit is not None and profit > MIN_TARGET_PROFIT_PCT


def predicted_profit_pct(setup):
    """Profit to the 1.618 target, with a preview before the side is chosen.

    Ready setups use the actual fill or planned 0.786 entry. Before a side is
    chosen, the average of the long and short 0.786 potential profits gives a
    preview for the current day's range.
    """
    profit = target_profit_pct(setup)
    if profit is not None:
        return profit
    top, bottom = setup["day_high"], setup["day_low"]
    size = top - bottom
    if size <= 0:
        return None
    long_entry = bottom + size * ENTRY
    short_entry = top - size * ENTRY
    if long_entry <= 0 or short_entry <= 0:
        return None
    long_profit = size * (TARGET - ENTRY) / long_entry * 100.0
    short_profit = size * (TARGET - ENTRY) / short_entry * 100.0
    return (long_profit + short_profit) / 2.0


def predicted_stop_loss_pct(setup):
    """Loss to the 0.2 stop, with a preview before the side is chosen.

    Ready setups use the actual fill or planned 0.786 entry. Before a side is
    chosen, the average of the long and short potential losses gives a preview
    for the current day's range.
    """
    loss = stop_loss_pct(setup)
    if loss is not None:
        return loss
    top, bottom = setup["day_high"], setup["day_low"]
    size = top - bottom
    if size <= 0:
        return None
    long_entry = bottom + size * ENTRY
    short_entry = top - size * ENTRY
    if long_entry <= 0 or short_entry <= 0:
        return None
    long_loss = -size * (ENTRY - STOP) / long_entry * 100.0
    short_loss = -size * (ENTRY - STOP) / short_entry * 100.0
    return (long_loss + short_loss) / 2.0
