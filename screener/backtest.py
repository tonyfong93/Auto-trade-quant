"""Replay the swing and day-trade setups on past bars.

Signals are decided on a bar's close and filled at the next bar's open, so no
trade uses information from after its entry. When one bar touches both the stop
and the target the stop is assumed to come first, because bars do not show the
order. A bar that opens beyond the stop or target is filled at its open.
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd

from .data import MARKET_TZ, market_timezone
from .daytrade import evaluate_day
from .rangetrade import find_range_trade
from .signals import evaluate

TRADE_COLUMNS = [
    "ticker", "side", "entry_time", "entry", "stop", "target",
    "exit_time", "exit", "reason", "return_pct", "r_multiple",
]
MIN_RANGE_TARGET_PCT = 1.0  # 0.786 day-trade backtest needs >1% to the 1.618 target
DEFAULT_CAPITAL = 100_000.0  # default starting asset money for the backtest


def simulate_exit(bars, start, side, stop, target):
    """Walk bars from position start; return (position, price, reason)."""
    sign = 1 if side == "long" else -1
    opens, highs, lows = (bars[name].to_numpy(dtype=float) for name in ("Open", "High", "Low"))
    for i in range(start, len(bars)):
        worst, best = (lows[i], highs[i]) if side == "long" else (highs[i], lows[i])
        if (opens[i] - stop) * sign <= 0:
            return i, float(opens[i]), "stop"
        if (opens[i] - target) * sign >= 0:
            return i, float(opens[i]), "target"
        if (worst - stop) * sign <= 0:
            return i, float(stop), "stop"
        if (best - target) * sign >= 0:
            return i, float(target), "target"
    return len(bars) - 1, float(bars["Close"].iloc[-1]), "end"


def exit_after_fill(bars, fill, side, stop, target):
    """Exit of a trade filled inside bar fill, as (position, price, reason).

    The order of prices inside that bar is unknown, so it can only count
    against the trade: it can hit the stop but not the target.
    """
    if side == "long":
        stopped = float(bars["Low"].iloc[fill]) <= stop
    else:
        stopped = float(bars["High"].iloc[fill]) >= stop
    if stopped:
        return fill, float(stop), "stop"
    return simulate_exit(bars, fill + 1, side, stop, target)


def _trade(ticker, bars, start, side, stop, target, cost_pct, end_reason):
    """Open at the start bar's open, or return None if the levels are passed."""
    sign = 1 if side == "long" else -1
    entry = float(bars["Open"].iloc[start])
    if (entry - stop) * sign <= 0 or (target - entry) * sign <= 0:
        return None
    result = simulate_exit(bars, start, side, stop, target)
    return _record(ticker, bars, start, side, entry, stop, target, result, cost_pct, end_reason)


def _record(ticker, bars, start, side, entry, stop, target, result, cost_pct, end_reason):
    sign = 1 if side == "long" else -1
    position, price, reason = result
    return_pct = (price - entry) * sign / entry * 100.0 - cost_pct
    risk_pct = abs(entry - stop) / entry * 100.0
    return position, {
        "ticker": ticker,
        "side": side,
        "entry_time": bars.index[start],
        "entry": entry,
        "stop": float(stop),
        "target": float(target),
        "exit_time": bars.index[position],
        "exit": price,
        "reason": end_reason if reason == "end" else reason,
        "return_pct": return_pct,
        "r_multiple": return_pct / risk_pct,
    }


def backtest_swing(ticker, prices, settings, cost_pct=0.0):
    """Buy the first close above resistance when rules 1 and 7 pass.

    Stop: last confirmed swing low. Target: Fib 1.618. One position at a time.
    The options rules are left out because past open interest is unavailable.
    """
    trades = []
    closes = prices["Close"].to_numpy(dtype=float)
    i = settings.lookback
    while i < len(prices) - 1:
        if closes[i] > closes[i - 1]:
            row = evaluate(prices.iloc[i + 1 - settings.lookback : i + 1], None, settings)
            lows = [pivot.price for pivot in row["pivots"] if pivot.kind == "low"]
            if (
                row["breakout"]
                and closes[i - 1] <= row["resistance"]
                and row["rule_breakout_tests"]
                and row["rule_washes"]
                and lows
            ):
                result = _trade(
                    ticker, prices, i + 1, "long", lows[-1], row["fib_1618"], cost_pct, "open"
                )
                if result:
                    position, trade = result
                    trades.append(trade)
                    i = max(position, i + 1)
                    continue
        i += 1
    return trades


def _without_final_candle(today):
    """Keep only the last candle's open, so that nothing is held to the close."""
    tradable = today.astype({name: float for name in ("Open", "High", "Low", "Close")})
    final = tradable.index[-1]
    tradable.loc[final, ["High", "Low", "Close"]] = tradable.loc[final, "Open"]
    return tradable


def backtest_range_session(ticker, today, settings, cost_pct=0.0):
    """Trade Fib 0.786 of the day's range: long after high tests, short after low tests.

    Stop: Fib 0.2. Target: Fib 1.618. Entries are only taken when the target
    is more than 1% beyond the fill price. Otherwise closed before the market
    shuts.
    """
    setup = find_range_trade(today, settings, end=len(today) - 1)
    if setup["fill"] is None:
        return None
    fill, side, stop, target, entry = (
        setup[name] for name in ("fill", "side", "stop", "target", "fill_price")
    )
    sign = 1 if side == "long" else -1
    if (target - entry) * sign / entry * 100.0 <= MIN_RANGE_TARGET_PCT:
        return None
    tradable = _without_final_candle(today)
    result = exit_after_fill(tradable, fill, side, stop, target)
    return _record(
        ticker, tradable, fill, side, entry, stop, target, result, cost_pct, "day end"
    )[1]


def backtest_day_session(ticker, previous, today, settings, cost_pct=0.0):
    """Trade the first breakout from the narrow range in the target direction.

    Stop: the other side of the range. Target: Fib 2.618. A trade that reached
    neither is closed at the last candle's open, before the market shuts.
    """
    if len(today) <= settings.min_candles + 1:
        return None
    setup = evaluate_day(previous, today.iloc[:1], settings)
    if not setup["signal"]:
        return None
    highs = today["High"].cummax().to_numpy(dtype=float)
    lows = today["Low"].cummin().to_numpy(dtype=float)
    closes = today["Close"].to_numpy(dtype=float)
    tradable = _without_final_candle(today)
    for i in range(settings.min_candles, len(today) - 2):
        high, low = highs[i - 1], lows[i - 1]
        if (high - low) / setup["open"] * 100.0 > settings.max_band_pct:
            return None
        if setup["direction"] == "up" and closes[i] > high:
            side, stop = "long", low
        elif setup["direction"] == "down" and closes[i] < low:
            side, stop = "short", high
        else:
            continue
        result = _trade(ticker, tradable, i + 1, side, stop, setup["target"], cost_pct, "day end")
        return result[1] if result else None
    return None


def finished_sessions(bars, now=None, tz=MARKET_TZ):
    """Split intraday bars by day, leaving out a session still in progress.

    tz is the exchange's timezone: New York by default, Hong Kong for HKEX.
    A naive now is taken as that market's clock time; an aware one is converted.
    Both markets close at 16:00 local time.
    """
    zone = ZoneInfo(tz)
    now = now or datetime.now(zone)
    if now.tzinfo is not None:
        now = now.astimezone(zone)
    sessions = [group for _, group in bars.groupby(bars.index.date)]
    if sessions and sessions[-1].index[0].date() == now.date() and now.hour < 16:
        sessions.pop()
    return sessions


def backtest_day(ticker, bars, settings, cost_pct=0.0, now=None, range_trade=False):
    """Replay the 0.786 setup if range_trade is set, else the range breakout."""
    sessions = finished_sessions(bars, now, market_timezone(ticker))
    if range_trade:
        trades = (backtest_range_session(ticker, today, settings, cost_pct) for today in sessions)
        return [trade for trade in trades if trade]
    trades = (
        backtest_day_session(ticker, previous, today, settings, cost_pct)
        for previous, today in zip(sessions, sessions[1:])
    )
    return [trade for trade in trades if trade]


def summarize_trades(trades, starting_capital=DEFAULT_CAPITAL):
    """Return (trades table, statistics over closed trades).

    final_assets applies the summed percentage return to a fixed position
    size equal to starting_capital (equal-sized trades, not compounded).
    """
    table = pd.DataFrame(trades, columns=TRADE_COLUMNS)
    closed = table[table["reason"] != "open"].sort_values("exit_time")
    returns = closed["return_pct"].astype(float)
    gains, losses = returns[returns > 0].sum(), -returns[returns < 0].sum()
    curve = returns.cumsum()
    drawdown = (curve.cummax().clip(lower=0) - curve).max() if len(closed) else None
    total = float(returns.sum())
    starting_capital = float(starting_capital)
    return table, {
        "trades": len(closed),
        "open": len(table) - len(closed),
        "win_rate": float((returns > 0).mean() * 100) if len(closed) else None,
        "average": float(returns.mean()) if len(closed) else None,
        "average_r": float(closed["r_multiple"].astype(float).mean()) if len(closed) else None,
        "total": total,
        "starting_capital": starting_capital,
        "final_assets": starting_capital * (1.0 + total / 100.0),
        "profit_factor": float(gains / losses) if losses else None,
        "drawdown": None if drawdown is None else float(drawdown),
    }
