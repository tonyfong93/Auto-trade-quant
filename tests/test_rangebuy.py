import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from screener.backtest import backtest_range_session  # noqa: E402
from screener.daytrade import DaySettings  # noqa: E402
from screener.rangebuy import find_range_buy  # noqa: E402

# Range 100-110: buy 107.86, target 116.18, stop 102.
HIGH_TESTS = [100, 105, 110, 105, 104, 109.5, 105, 104, 109.2, 109]
LOW_TESTS = [110, 105, 100, 105, 106, 100.5, 105, 106, 100.8, 101]


def day(closes):
    closes = [float(value) for value in closes]
    opens = [closes[0]] + closes[:-1]
    return pd.DataFrame(
        {
            "Open": opens,
            "High": [max(pair) for pair in zip(opens, closes)],
            "Low": [min(pair) for pair in zip(opens, closes)],
            "Close": closes,
        },
        index=pd.date_range("2026-12-22 09:30", periods=len(closes), freq="2min"),
    )


class RangeBuyTest(unittest.TestCase):
    settings = DaySettings(min_candles=10)

    def trade(self, closes, **options):
        return backtest_range_session("T", day(closes), self.settings, **options)

    def test_buys_pullback_after_high_tests_and_reaches_target(self):
        trade = self.trade(HIGH_TESTS + [107, 112, 117, 117], cost_pct=0.1)

        self.assertEqual((trade["side"], trade["reason"]), ("long", "target"))
        for key, level in (("entry", 107.86), ("target", 116.18), ("stop", 102)):
            self.assertAlmostEqual(trade[key], level)
        self.assertAlmostEqual(trade["return_pct"], (116.18 / 107.86 - 1) * 100 - 0.1)

    def test_buys_rise_after_low_tests_and_stops(self):
        trade = self.trade(LOW_TESTS + [105, 108, 101.5, 101])

        self.assertAlmostEqual(trade["entry"], 107.86)
        self.assertEqual(trade["reason"], "stop")
        self.assertAlmostEqual(trade["exit"], 102)

    def test_default_buys_as_soon_as_the_third_touch_is_in(self):
        closes = [100, 110, 104, 104, 109.5, 104, 104, 109.2, 107, 108]
        setup = find_range_buy(day(closes), DaySettings())

        self.assertEqual((setup["fill"], setup["high_touches"]), (8, 3))
        self.assertAlmostEqual(setup["fill_price"], 107.86)

    def test_closes_before_the_market_does(self):
        trade = self.trade(HIGH_TESTS + [107, 108.5, 120])
        self.assertEqual((trade["reason"], trade["exit"]), ("day end", 108.5))

    def test_two_touches_or_hovering_are_not_enough(self):
        for closes in (
            [100, 105, 110, 105, 104, 109.5, 105, 104, 105, 106],
            [100, 105, 110, 109.5, 109.8, 109.4, 109.9, 109.5, 109.8, 109.6],
        ):
            setup = find_range_buy(day(closes + [107, 108]), self.settings)
            self.assertFalse(setup["ready"], closes)
            self.assertIsNone(setup["fill"])

    def test_later_candles_do_not_change_levels_after_the_fill(self):
        rise = find_range_buy(day(HIGH_TESTS + [107, 130]), self.settings)
        fall = find_range_buy(day(HIGH_TESTS + [107, 90]), self.settings)
        self.assertEqual(rise, fall)

    def test_gap_across_the_buy_point_fills_at_the_open(self):
        today = day(HIGH_TESTS + [107, 107, 107])
        today.iloc[10, :] = [106.5, 107.0, 106.0, 107.0]
        setup = find_range_buy(today, self.settings)
        self.assertEqual((setup["fill"], setup["fill_price"]), (10, 106.5))

    def test_entry_candle_can_stop_but_not_reach_the_target(self):
        today = day(HIGH_TESTS + [107, 108, 108])
        today.iloc[10, :] = [109.0, 120.0, 107.0, 108.0]
        self.assertEqual(backtest_range_session("T", today, self.settings)["reason"], "day end")
        today.iloc[10, 2] = 101.0
        self.assertEqual(backtest_range_session("T", today, self.settings)["reason"], "stop")
        self.assertIsNone(self.trade(HIGH_TESTS + [107]))


if __name__ == "__main__":
    unittest.main()
