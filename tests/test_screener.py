import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from screener import options  # noqa: E402
from screener.data import DemoProvider, clean_chain  # noqa: E402
from screener.signals import Settings, evaluate  # noqa: E402
from screener.swings import count_tests, zigzag  # noqa: E402


def bars(closes):
    closes = [float(value) for value in closes]
    return pd.DataFrame({"High": closes, "Low": closes, "Close": closes})


def path(*points, step=1.0):
    """Straight-line closes through the given turning points."""
    closes = [float(points[0])]
    for target in points[1:]:
        while abs(closes[-1] - target) > 1e-9:
            move = min(step, abs(target - closes[-1]))
            closes.append(closes[-1] + (move if target > closes[-1] else -move))
    return closes


def chain_of(rows):
    return pd.DataFrame(rows, columns=["strike", "t", "iv", "oi", "is_call"])


class ZigzagTest(unittest.TestCase):
    def test_finds_alternating_confirmed_pivots(self):
        closes = path(100, 110, 100, 112, 101, 107)
        pivots = zigzag(closes, closes, 5)

        self.assertEqual(
            [(pivot.kind, pivot.price) for pivot in pivots],
            [("high", 110), ("low", 100), ("high", 112), ("low", 101)],
        )
        self.assertEqual(closes[pivots[0].index], 110)

    def test_ignores_moves_smaller_than_reversal(self):
        closes = path(100, 103, 101, 104, 102)
        self.assertEqual(zigzag(closes, closes, 5), [])

    def test_count_tests_uses_kind_and_tolerance(self):
        closes = path(100, 110, 100, 109, 100, 104, 96, 110.5, 100)
        pivots = zigzag(closes, closes, 5)

        self.assertEqual(count_tests(pivots, "high", 110, 2), 3)
        self.assertEqual(count_tests(pivots, "high", 110, 0.1), 1)
        self.assertEqual(count_tests(pivots, "low", 110, 2), 0)


class OptionsTest(unittest.TestCase):
    def test_greeks_match_black_scholes_reference(self):
        delta, gamma = options.greeks(100, [100, 100], [1, 1], [0.2, 0.2], [True, False], rate=0.05)

        self.assertAlmostEqual(delta[0], 0.6368, places=4)
        self.assertAlmostEqual(delta[1], -0.3632, places=4)
        self.assertAlmostEqual(gamma[0], 0.018762, places=6)
        self.assertAlmostEqual(gamma[0], gamma[1])

    def test_exposure_by_strike_signs_and_totals(self):
        chain = chain_of(
            [(100, 0.1, 0.3, 10, True), (100, 0.1, 0.3, 4, False), (110, 0.1, 0.3, 5, True)]
        )
        table = options.exposure_by_strike(chain, 100, rate=0.0)
        delta, gamma = options.greeks(100, [100], [0.1], [0.3], [True], rate=0.0)

        self.assertAlmostEqual(table.loc[100, "call_dex"], delta[0] * 10 * 100 * 100)
        self.assertLess(table.loc[100, "put_dex"], 0)
        self.assertAlmostEqual(table.loc[100, "net_gex"], gamma[0] * 6 * 100 * 100 * 100 * 0.01)
        self.assertEqual(table.loc[110, "put_gex"], 0)

    def test_gamma_flip_lies_between_put_and_call_strikes(self):
        chain = chain_of([(90, 0.1, 0.3, 1000, False), (110, 0.1, 0.3, 1000, True)])

        flip = options.gamma_flip(chain, 100)

        self.assertTrue(95 < flip < 105)
        self.assertLess(options.net_gex_at(chain, flip - 3), 0)
        self.assertGreater(options.net_gex_at(chain, flip + 3), 0)

    def test_gamma_flip_is_none_without_a_sign_change(self):
        chain = chain_of([(100, 0.1, 0.3, 1000, True)])
        self.assertIsNone(options.gamma_flip(chain, 100))

    def test_summarize_reports_walls_and_delta_ratio(self):
        chain = chain_of(
            [(90, 0.1, 0.3, 500, False), (105, 0.1, 0.3, 4000, True), (120, 0.1, 0.3, 100, True)]
        )
        summary = options.summarize(chain, 100)

        self.assertEqual(summary["call_wall"], 105)
        self.assertEqual(summary["put_wall"], 90)
        self.assertGreater(summary["net_dex"], 0)
        self.assertTrue(0 < summary["dex_ratio"] <= 1)


class CleanChainTest(unittest.TestCase):
    def test_drops_dead_contracts_and_repairs_bad_iv(self):
        raw = chain_of(
            [
                (100, 0.1, 0.30, 10, True),
                (105, 0.1, 0.00001, 10, True),
                (110, 0.1, np.nan, 10, True),
                (95, 0.1, 0.50, 0, False),
                (500, 0.1, 0.40, 10, True),
                (90, 0.1, 0.40, np.nan, False),
            ]
        )
        chain = clean_chain([raw], spot=100)

        self.assertEqual(chain["strike"].tolist(), [100, 105, 110])
        self.assertEqual(chain["iv"].tolist(), [0.30, 0.30, 0.30])

    def test_returns_empty_when_no_iv_is_usable(self):
        raw = chain_of([(100, 0.1, 0.0, 10, True)])
        self.assertTrue(clean_chain([raw], spot=100).empty)


class EvaluateTest(unittest.TestCase):
    # Three rejections near 110 between dips toward 100, then a breakout.
    closes = path(100, 110, 100.5, 109.5, 100, 110, 104, 112)

    def test_price_rules(self):
        row = evaluate(bars(self.closes), None)

        self.assertEqual(row["resistance"], 110)
        self.assertEqual(row["resistance_tests"], 3)
        self.assertTrue(row["rule_breakout_tests"])
        self.assertTrue(row["breakout"])
        self.assertAlmostEqual(row["fib_1618"], 100 + 10 * 1.618)
        self.assertAlmostEqual(row["fib_2618"], 100 + 10 * 2.618)
        self.assertEqual(row["washes"], 3)
        self.assertTrue(row["rule_washes"])
        self.assertIsNone(row["squeeze_risk"])
        self.assertFalse(row["rule_delta"])
        self.assertEqual(row["score"], 2)

    def test_attempts_outside_range_fail_the_rule(self):
        row = evaluate(bars(self.closes), None, Settings(tests_min=4, tests_max=5))
        self.assertFalse(row["rule_breakout_tests"])

    def test_options_rules_pass_with_call_heavy_chain_at_resistance(self):
        chain = chain_of([(110, 0.1, 0.3, 5000, True), (80, 0.1, 0.3, 100, False)])
        row = evaluate(bars(self.closes), chain)

        self.assertEqual(row["call_wall"], 110)
        self.assertEqual(row["wall_tests"], 3)
        self.assertTrue(row["rule_wall_tests"])
        self.assertTrue(row["rule_delta"])
        self.assertFalse(row["squeeze_risk"])
        self.assertEqual(row["score"], 4)

    def test_put_heavy_chain_fails_delta_and_flags_squeeze(self):
        chain = chain_of([(110, 0.1, 0.3, 5000, False), (112, 0.1, 0.3, 100, True)])
        row = evaluate(bars(self.closes), chain)

        self.assertFalse(row["rule_delta"])
        self.assertLess(row["net_gex"], 0)
        self.assertTrue(row["squeeze_risk"])

    def test_spot_near_gamma_zero_flags_squeeze(self):
        chain = chain_of([(102, 0.1, 0.3, 1000, False), (122, 0.1, 0.3, 1050, True)])
        row = evaluate(bars(self.closes), chain, Settings(flip_warn_pct=3))

        self.assertLessEqual(abs(row["flip_distance_pct"]), 3)
        self.assertTrue(row["squeeze_risk"])

    def test_demo_data_evaluates_end_to_end(self):
        provider = DemoProvider()
        prices = provider.prices("DEMO")
        chain = provider.chain("DEMO", float(prices["Close"].iloc[-1]), 45)
        row = evaluate(prices, chain)

        self.assertFalse(chain.empty)
        self.assertIsNotNone(row["net_dex"])
        self.assertTrue(0 <= row["score"] <= 4)


if __name__ == "__main__":
    unittest.main()
