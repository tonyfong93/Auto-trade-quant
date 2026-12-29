import sys
import unittest
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from screener.backtest import backtest_range_session  # noqa: E402
from screener.daytrade import DaySettings  # noqa: E402
from screener.rangetrade import (  # noqa: E402
    MIN_TARGET_PROFIT_PCT,
    entry_price,
    find_range_trade,
    meets_target_minimum,
    predicted_profit_pct,
    predicted_stop_loss_pct,
    range_setup,
    stop_loss_pct,
    target_profit_pct,
)

# Range 100-110. Long: entry 107.86, target 116.18, stop 102.
# Short: entry 102.14, target 93.82, stop 108.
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


class RangeTradeTest(unittest.TestCase):
    settings = DaySettings(min_candles=10)
    any_length = DaySettings()

    def trade(self, closes, **options):
        return backtest_range_session("T", day(closes), self.settings, **options)

    def test_buys_pullback_after_high_tests_and_reaches_target(self):
        trade = self.trade(HIGH_TESTS + [107, 112, 117, 117], cost_pct=0.1)

        self.assertEqual((trade["side"], trade["reason"]), ("long", "target"))
        for key, level in (("entry", 107.86), ("target", 116.18), ("stop", 102)):
            self.assertAlmostEqual(trade[key], level)
        self.assertAlmostEqual(trade["return_pct"], (116.18 / 107.86 - 1) * 100 - 0.1)

    def test_shorts_after_low_tests_with_mirrored_levels(self):
        trade = self.trade(LOW_TESTS + [103, 98, 93, 93], cost_pct=0.1)

        self.assertEqual((trade["side"], trade["reason"]), ("short", "target"))
        for key, level in (("entry", 102.14), ("target", 93.82), ("stop", 108)):
            self.assertAlmostEqual(trade[key], level)
        self.assertAlmostEqual(trade["return_pct"], (1 - 93.82 / 102.14) * 100 - 0.1)

        trade = self.trade(LOW_TESTS + [103, 109, 109])
        self.assertEqual(trade["reason"], "stop")
        self.assertAlmostEqual(trade["exit"], 108)

    def test_edge_with_more_touches_sets_the_side(self):
        both = [100, 110, 100, 110, 100, 110]
        for closes, side in ((both, None), (both + [105, 105, 110], "long"), (both + [100], "short")):
            self.assertEqual(range_setup(closes, closes, self.any_length)["side"], side, closes)

    def test_default_buys_as_soon_as_the_third_touch_is_in(self):
        closes = [100, 110, 104, 104, 109.5, 104, 104, 109.2, 107, 108]
        setup = find_range_trade(day(closes), DaySettings())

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
            setup = find_range_trade(day(closes + [107, 108]), self.settings)
            self.assertIsNone(setup["side"], closes)
            self.assertIsNone(setup["fill"])

    def test_later_candles_do_not_change_levels_after_the_fill(self):
        rise = find_range_trade(day(HIGH_TESTS + [107, 130]), self.settings)
        fall = find_range_trade(day(HIGH_TESTS + [107, 90]), self.settings)
        self.assertEqual(rise, fall)

    def test_gap_across_the_buy_point_fills_at_the_open(self):
        today = day(HIGH_TESTS + [107, 107, 107])
        today.iloc[10, :] = [106.5, 107.0, 106.0, 107.0]
        setup = find_range_trade(today, self.settings)
        self.assertEqual((setup["fill"], setup["fill_price"]), (10, 106.5))

    def test_long_entry_needs_target_more_than_one_percent_away(self):
        # Range 100-101.2: entry 100.9432, target 101.9416, only 0.99% away.
        skipped = [100 + (value - 100) * 1.2 / 10 for value in HIGH_TESTS]
        skipped += [100.64, 101.2, 101.95, 102.0]
        self.assertIsNotNone(find_range_trade(day(skipped), self.settings)["fill"])
        self.assertIsNone(self.trade(skipped))

        # Range 100-101.3: entry 101.0218, target 102.1034, 1.07% away.
        taken = [100 + (value - 100) * 1.3 / 10 for value in HIGH_TESTS]
        taken += [100.84, 101.25, 102.15, 102.2]
        trade = self.trade(taken)
        self.assertEqual((trade["side"], trade["reason"]), ("long", "target"))
        self.assertAlmostEqual(trade["entry"], 100 + 1.3 * 0.786)

    def test_short_entry_needs_target_more_than_one_percent_away(self):
        def scaled(size):
            return [100 - (110 - value) * size / 10 for value in LOW_TESTS]

        # Range 98.82-100: target is 0.99% below the entry, skipped.
        entry, target = 100 - 1.18 * 0.786, 100 - 1.18 * 1.618
        skipped = scaled(1.18) + [entry + 0.2, entry - 0.25, target - 0.1, target - 0.2]
        self.assertIsNotNone(find_range_trade(day(skipped), self.settings)["fill"])
        self.assertIsNone(self.trade(skipped))

        # Range 98.8-100: target is 1.01% below the entry, taken.
        entry, target = 100 - 1.2 * 0.786, 100 - 1.2 * 1.618
        taken = scaled(1.2) + [entry + 0.2, entry - 0.25, target - 0.1, target - 0.2]
        trade = self.trade(taken)
        self.assertEqual((trade["side"], trade["reason"]), ("short", "target"))

    def test_gap_fill_uses_the_actual_open_for_the_target_distance(self):
        base = [100 + (value - 100) * 1.3 / 10 for value in HIGH_TESTS[:-1]] + [101.0]
        for open_price, taken in ((101.03, True), (101.2, False)):
            today = day(base + [open_price, 101.4, 102.2, 102.2])
            today.iloc[10, 0] = open_price
            today.iloc[10, 1] = max(open_price, today.iloc[10, 3])
            today.iloc[10, 2] = min(open_price, today.iloc[10, 3])
            setup = find_range_trade(today, self.settings)
            self.assertEqual((setup["fill"], setup["fill_price"]), (10, open_price))
            trade = backtest_range_session("T", today, self.settings)
            self.assertEqual(trade is not None, taken, open_price)
            if trade:
                self.assertEqual(trade["entry"], open_price)

    def test_live_signal_uses_the_same_target_minimum_as_the_backtest(self):
        large = find_range_trade(day(HIGH_TESTS), self.settings)
        self.assertEqual((large["side"], large["fill"]), ("long", None))
        self.assertGreater(target_profit_pct(large), MIN_TARGET_PROFIT_PCT)
        self.assertTrue(meets_target_minimum(large))

        small_closes = [100 + (value - 100) * 1.2 / 10 for value in HIGH_TESTS]
        small = find_range_trade(day(small_closes), self.settings)
        self.assertEqual((small["side"], small["fill"]), ("long", None))
        self.assertLess(target_profit_pct(small), MIN_TARGET_PROFIT_PCT)
        self.assertFalse(meets_target_minimum(small))

        not_ready = find_range_trade(day([100, 100, 100]), self.settings)
        self.assertIsNone(target_profit_pct(not_ready))
        self.assertFalse(meets_target_minimum(not_ready))

    def test_predicted_profit_previews_both_sides_until_ready(self):
        setup = find_range_trade(day([100, 110, 100]), self.settings)
        self.assertIsNone(setup["side"])
        self.assertIsNone(target_profit_pct(setup))
        long_entry = 100 + 10 * 0.786
        long_profit = (100 + 10 * 1.618 - long_entry) / long_entry * 100
        short_entry = 110 - 10 * 0.786
        short_profit = (short_entry - (110 - 10 * 1.618)) / short_entry * 100
        self.assertAlmostEqual(
            predicted_profit_pct(setup), (long_profit + short_profit) / 2
        )

        # Once the side is known, the predicted profit is the actual setup profit.
        large = find_range_trade(day(HIGH_TESTS), self.settings)
        self.assertEqual(predicted_profit_pct(large), target_profit_pct(large))

        flat = find_range_trade(day([100, 100]), self.settings)
        self.assertIsNone(predicted_profit_pct(flat))

    def test_predicted_stop_loss_for_ready_and_preview_setups(self):
        long_setup = find_range_trade(day(HIGH_TESTS), self.settings)
        self.assertEqual(long_setup["side"], "long")
        self.assertAlmostEqual(
            stop_loss_pct(long_setup),
            (long_setup["stop"] - long_setup["entry"]) / long_setup["entry"] * 100.0,
        )
        self.assertLess(stop_loss_pct(long_setup), 0)
        self.assertEqual(
            predicted_stop_loss_pct(long_setup), stop_loss_pct(long_setup)
        )

        short_setup = find_range_trade(day(LOW_TESTS), self.settings)
        self.assertEqual(short_setup["side"], "short")
        self.assertAlmostEqual(
            stop_loss_pct(short_setup),
            (short_setup["entry"] - short_setup["stop"]) / short_setup["entry"] * 100.0,
        )
        self.assertLess(stop_loss_pct(short_setup), 0)

        preview = find_range_trade(day([100, 110, 100]), self.settings)
        self.assertIsNone(preview["side"])
        self.assertIsNone(stop_loss_pct(preview))
        long_entry = 100 + 10 * 0.786
        long_loss = -(10 * (0.786 - 0.2)) / long_entry * 100
        short_entry = 110 - 10 * 0.786
        short_loss = -(10 * (0.786 - 0.2)) / short_entry * 100
        self.assertAlmostEqual(
            predicted_stop_loss_pct(preview), (long_loss + short_loss) / 2
        )
        self.assertIsNone(predicted_stop_loss_pct(find_range_trade(day([100, 100]), self.settings)))

    def test_target_minimum_is_strictly_more_than_one_percent(self):
        setup = {"side": "long", "entry": 100.0, "target": 101.0, "fill": None, "fill_price": None}
        self.assertAlmostEqual(target_profit_pct(setup), MIN_TARGET_PROFIT_PCT)
        self.assertFalse(meets_target_minimum(setup))
        self.assertTrue(meets_target_minimum(setup | {"target": 101.001}))

        short = {"side": "short", "entry": 100.0, "target": 99.0, "fill": 5, "fill_price": 100.0}
        self.assertAlmostEqual(target_profit_pct(short), MIN_TARGET_PROFIT_PCT)
        self.assertFalse(meets_target_minimum(short))
        self.assertTrue(meets_target_minimum(short | {"target": 98.9}))

    def test_gap_fill_profit_uses_the_actual_open(self):
        base = [100 + (value - 100) * 1.3 / 10 for value in HIGH_TESTS[:-1]] + [101.0]
        for open_price, taken in ((101.03, True), (101.2, False)):
            today = day(base + [open_price, 101.4, 102.2, 102.2])
            today.iloc[10, 0] = open_price
            today.iloc[10, 1] = max(open_price, today.iloc[10, 3])
            today.iloc[10, 2] = min(open_price, today.iloc[10, 3])
            setup = find_range_trade(today, self.settings)
            self.assertEqual((setup["fill"], setup["fill_price"]), (10, open_price))
            self.assertEqual(entry_price(setup), open_price)
            self.assertEqual(meets_target_minimum(setup), taken, open_price)
            self.assertAlmostEqual(
                target_profit_pct(setup),
                (setup["target"] - open_price) / open_price * 100.0,
            )

    def test_entry_candle_can_stop_but_not_reach_the_target(self):
        today = day(HIGH_TESTS + [107, 108, 108])
        today.iloc[10, :] = [109.0, 120.0, 107.0, 108.0]
        self.assertEqual(backtest_range_session("T", today, self.settings)["reason"], "day end")
        today.iloc[10, 2] = 101.0
        self.assertEqual(backtest_range_session("T", today, self.settings)["reason"], "stop")
        self.assertIsNone(self.trade(HIGH_TESTS + [107]))

        today = day(LOW_TESTS + [103, 102, 102])
        today.iloc[10, :] = [101.0, 103.0, 90.0, 102.0]
        self.assertEqual(backtest_range_session("T", today, self.settings)["reason"], "day end")
        today.iloc[10, 1] = 109.0
        self.assertEqual(backtest_range_session("T", today, self.settings)["reason"], "stop")


if __name__ == "__main__":
    unittest.main()
