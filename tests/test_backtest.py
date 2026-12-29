import os
import sys
import unittest
from datetime import datetime

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from screener.backtest import (  # noqa: E402
    backtest_day,
    backtest_day_session,
    backtest_swing,
    finished_sessions,
    simulate_exit,
    summarize_trades,
)
from screener.data import MassiveProvider  # noqa: E402
from screener.daytrade import DaySettings  # noqa: E402
from screener.signals import Settings  # noqa: E402
from tests.test_screener import path, session  # noqa: E402


def frame(rows):
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], dtype=float)


def daily(closes):
    bars = session("2026-01-01", closes)
    bars.index = pd.bdate_range("2026-01-01", periods=len(bars))
    return bars


class ExitTest(unittest.TestCase):
    def test_long_and_short_exits(self):
        cases = [
            ("long", [100, 111, 99, 105], 95, 110, (0, 110, "target")),
            ("long", [100, 111, 94, 105], 95, 110, (0, 95, "stop")),
            ("long", [93, 96, 92, 95], 95, 110, (0, 93, "stop")),
            ("long", [112, 113, 111, 112], 95, 110, (0, 112, "target")),
            ("long", [100, 105, 96, 104], 95, 110, (0, 104, "end")),
            ("short", [100, 101, 89, 95], 105, 90, (0, 90, "target")),
            ("short", [100, 106, 89, 95], 105, 90, (0, 105, "stop")),
        ]
        for side, bar, stop, target, expected in cases:
            self.assertEqual(simulate_exit(frame([bar]), 0, side, stop, target), expected)


class DayBacktestTest(unittest.TestCase):
    # High 102, low 98, close 100: upward target 108.472, downward 91.528.
    previous = session("2026-12-21", [100, 102, 98, 100])
    settings = DaySettings(min_candles=40)

    def quiet(self, base):
        return [base + 0.2 * (i % 2) for i in range(40)]

    def run_day(self, closes, cost=0.0):
        today = session("2026-12-22", closes)
        return today, backtest_day_session("T", self.previous, today, self.settings, cost)

    def test_long_enters_after_breakout_and_reaches_target(self):
        today, trade = self.run_day(self.quiet(100.5) + [101, 101.5, 109, 109], cost=0.1)

        self.assertEqual((trade["side"], trade["reason"]), ("long", "target"))
        self.assertEqual(trade["entry_time"], today.index[41])
        self.assertEqual((trade["entry"], trade["stop"]), (101, 100.5))
        self.assertAlmostEqual(trade["exit"], 98 + 4 * 2.618)
        self.assertAlmostEqual(trade["return_pct"], (trade["exit"] - 101) / 101 * 100 - 0.1)

    def test_short_stops_at_top_of_range(self):
        _, trade = self.run_day(self.quiet(99.4) + [99, 98.9, 100, 100])

        self.assertEqual((trade["side"], trade["reason"]), ("short", "stop"))
        self.assertAlmostEqual(trade["exit"], 99.6)
        self.assertAlmostEqual(trade["r_multiple"], -1)

    def test_unresolved_trade_closes_before_the_market_does(self):
        # The last candle would hit the target, but the trade is out at its open.
        today, trade = self.run_day(self.quiet(100.5) + [101, 101.2, 101.4, 109])

        self.assertEqual((trade["reason"], trade["exit"]), ("day end", 101.4))
        self.assertEqual(trade["exit_time"], today.index[-1])

    def test_no_trade_without_a_valid_breakout(self):
        cases = {
            "wrong direction": self.quiet(100.5) + [100.2, 100.1, 100],
            "breakout before 40 candles": self.quiet(100.5)[:30] + [102.5] * 20,
            "gap over 1%": self.quiet(101.5) + [102, 102.5, 103],
            "breakout on last bar": self.quiet(100.5) + [101],
            "entry would be on last bar": self.quiet(100.5) + [101, 101.2],
        }
        for name, closes in cases.items():
            self.assertIsNone(self.run_day(closes)[1], name)

    def test_breakout_from_the_first_candle_counts_by_default(self):
        today = session("2026-12-22", [100.5, 101, 101.2, 101.3])
        trade = backtest_day_session("T", self.previous, today, DaySettings())

        self.assertEqual(trade["entry_time"], today.index[2])
        self.assertEqual(trade["stop"], 100.5)

    def test_session_in_progress_is_left_out(self):
        today = session("2026-12-22", self.quiet(100.5) + [101, 101.2, 101.4])
        bars = pd.concat([self.previous, today])

        self.assertEqual(len(finished_sessions(bars, datetime(2026, 12, 22, 11))), 1)
        self.assertEqual(backtest_day("T", bars, self.settings, now=datetime(2026, 12, 22, 11)), [])
        self.assertEqual(len(backtest_day("T", bars, self.settings, now=datetime(2026, 12, 22, 16))), 1)


class SwingBacktestTest(unittest.TestCase):
    # Three highs near 110 and three washes, then a close above resistance.
    base = path(105, 100, 110, 100.5, 109.5, 100, 110, 104, 111)
    settings = Settings(lookback=len(base) - 5)

    def test_enters_on_next_open_with_swing_low_stop_and_fib_target(self):
        prices = daily(self.base + path(112, 118))
        (trade,) = backtest_swing("T", prices, self.settings)

        self.assertEqual(trade["entry_time"], prices.index[len(self.base)])
        self.assertEqual((trade["entry"], trade["stop"]), (111, 104))
        self.assertAlmostEqual(trade["target"], 100 + 10 * 1.618)
        self.assertEqual(trade["reason"], "target")

    def test_later_bars_do_not_change_the_entry(self):
        up = backtest_swing("T", daily(self.base + path(112, 118)), self.settings)[0]
        down = backtest_swing("T", daily(self.base + path(110, 95)), self.settings)[0]

        for key in ("entry_time", "entry", "stop", "target"):
            self.assertEqual(up[key], down[key])
        self.assertEqual((down["reason"], down["exit"]), ("stop", 104))

    def test_attempts_rule_blocks_the_trade(self):
        settings = Settings(lookback=self.settings.lookback, tests_min=4)
        self.assertEqual(backtest_swing("T", daily(self.base + path(112, 118)), settings), [])


class SummaryTest(unittest.TestCase):
    def trade(self, day, value, reason="target"):
        return {"exit_time": pd.Timestamp(day), "return_pct": value, "r_multiple": value / 2, "reason": reason}

    def test_statistics_ignore_open_trades_and_follow_exit_order(self):
        trades = [
            self.trade("2026-01-03", 4), self.trade("2026-01-01", -2), self.trade("2026-01-02", -1),
            self.trade("2026-01-04", 50, "open"),
        ]
        table, stats = summarize_trades(trades)

        self.assertEqual((len(table), stats["trades"], stats["open"]), (4, 3, 1))
        self.assertAlmostEqual(stats["win_rate"], 100 / 3)
        self.assertAlmostEqual(stats["total"], 1)
        self.assertAlmostEqual(stats["profit_factor"], 4 / 3)
        self.assertAlmostEqual(stats["drawdown"], 3)

    def test_empty_result_has_no_statistics(self):
        _, stats = summarize_trades([])
        self.assertEqual(stats["trades"], 0)
        self.assertIsNone(stats["win_rate"])
        self.assertEqual(stats["final_assets"], 100_000)

    def test_final_assets_use_fixed_starting_capital(self):
        trades = [
            self.trade("2026-01-01", 4), self.trade("2026-01-02", -2),
            self.trade("2026-01-03", -1), self.trade("2026-01-04", 50, "open"),
        ]
        _, stats = summarize_trades(trades)

        self.assertEqual(stats["starting_capital"], 100_000)
        self.assertAlmostEqual(stats["final_assets"], 101_000)
        _, custom = summarize_trades(trades, starting_capital=50_000)
        self.assertAlmostEqual(custom["final_assets"], 50_500)

    def test_final_assets_fall_when_returns_are_negative(self):
        _, stats = summarize_trades([self.trade("2026-01-01", -2.5)])
        self.assertAlmostEqual(stats["final_assets"], 97_500)


class MassiveHistoryTest(unittest.TestCase):
    def test_bars_follow_pagination(self):
        def bar(stamp, close):
            millis = int(pd.Timestamp(stamp, tz="America/New_York").timestamp() * 1000)
            return {"t": millis, "o": close, "h": close, "l": close, "c": close, "v": 5}

        def fetch(url, params):
            if url == "next":
                return {"results": [bar("2026-12-23 09:30", 2)]}
            return {"results": [bar("2026-12-22 09:30", 1)], "next_url": "next"}

        self.assertEqual(MassiveProvider(fetch=fetch).intraday("AAPL", 90)["Close"].tolist(), [1, 2])

    def test_bars_report_loading_progress_per_page(self):
        def bar(stamp, close):
            millis = int(pd.Timestamp(stamp, tz="America/New_York").timestamp() * 1000)
            return {"t": millis, "o": close, "h": close, "l": close, "c": close, "v": 5}

        def fetch(url, params):
            if url == "next":
                return {"results": [bar("2026-12-23 09:30", 2)]}
            return {"results": [bar("2026-12-22 09:30", 1)], "next_url": "next"}

        pages = []
        MassiveProvider(fetch=fetch).intraday(
            "AAPL", 90, progress=lambda loaded, page: pages.append((loaded, page))
        )
        self.assertEqual(pages, [(1, 1), (2, 2)])


if __name__ == "__main__":
    unittest.main()
