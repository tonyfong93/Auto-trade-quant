"""Day-trade signal from yesterday's range and today's 2-minute candles."""

from dataclasses import dataclass

FIB_TARGET = 2.618


@dataclass(frozen=True)
class DaySettings:
    max_gap_pct: float = 1.0
    min_candles: int = 40
    max_band_pct: float = 1.5
    min_touches: int = 3
    touch_zone_pct: float = 10.0


def split_sessions(bars):
    """Split intraday bars into (previous session, latest session)."""
    days = sorted(set(bars.index.date))
    if len(days) < 2:
        raise ValueError("need two trading sessions of intraday data")
    dates = bars.index.date
    return bars[dates == days[-2]], bars[dates == days[-1]]


def since_open_pct(session):
    """Percent change from one session's open to its latest close."""
    open_price = float(session["Open"].iloc[0])
    return (float(session["Close"].iloc[-1]) - open_price) / open_price * 100.0


def evaluate_day(previous, today, settings=DaySettings()):
    """Score one ticker for the day-trade setup.

    previous, today: DataFrames of intraday bars (Open, High, Low, Close) for
    the prior and the current session, oldest bar first.
    """
    prev_high = float(previous["High"].max())
    prev_low = float(previous["Low"].min())
    prev_close = float(previous["Close"].iloc[-1])
    open_price = float(today["Open"].iloc[0])
    last = float(today["Close"].iloc[-1])
    prev_range = prev_high - prev_low

    # Rule 1: project 2.618 of yesterday's range in the direction of the gap.
    if open_price > prev_close:
        direction = "up"
        target = prev_low + prev_range * FIB_TARGET
        reached_at_open = open_price >= target
    elif open_price < prev_close:
        direction = "down"
        target = prev_high - prev_range * FIB_TARGET
        reached_at_open = open_price <= target
    else:
        direction, target, reached_at_open = None, None, False

    # Rule 2: the open is within the allowed distance of yesterday's close.
    gap_pct = (open_price - prev_close) / prev_close * 100.0
    gap_ok = abs(gap_pct) <= settings.max_gap_pct

    # Rule 3: enough candles since the open, all inside a narrow band.
    candles = len(today)
    day_high = float(today["High"].max())
    day_low = float(today["Low"].min())
    band_pct = (day_high - day_low) / open_price * 100.0
    breakout_ready = candles >= settings.min_candles and band_pct <= settings.max_band_pct

    return {
        "direction": direction,
        "prev_high": prev_high,
        "prev_low": prev_low,
        "prev_close": prev_close,
        "open": open_price,
        "last": last,
        "since_open_pct": since_open_pct(today),
        "gap_pct": gap_pct,
        "gap_ok": gap_ok,
        "target": target,
        "reached_at_open": reached_at_open,
        "to_target_pct": None if target is None else (target - last) / last * 100.0,
        "signal": direction is not None and gap_ok and not reached_at_open,
        "candles": candles,
        "day_high": day_high,
        "day_low": day_low,
        "band_pct": band_pct,
        "breakout_ready": breakout_ready,
    }
