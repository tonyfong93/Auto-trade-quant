import unittest
from unittest.mock import patch

import pandas as pd

from screener.breadth import market_breadth, market_health, nasdaq_equities, scan_breadth


class BreadthTests(unittest.TestCase):
    def test_nasdaq_directory_filters_instruments_not_company_names(self):
        directory = pd.DataFrame({
            "Symbol": ["W", "GOOG", "ADR", "ABCW", "ETF", "TEST", "PREF", "U", "R"],
            "Security Name": [
                "Rights Inc - Common Stock", "Alphabet - Class C Capital Stock",
                "Example - American Depositary Shares", "ABC - Common Stock Purchase Warrants",
                "Example - Common Stock", "Test - Ordinary Shares", "ABC - Preferred Stock",
                "Example - Common Units", "Example - Rights to Ordinary Shares",
            ],
            "Test Issue": "N", "NextShares": "N", "ETF": "N",
        })
        directory.loc[4, "ETF"] = "Y"
        directory.loc[5, "Test Issue"] = "Y"
        self.assertEqual(nasdaq_equities(directory).tolist(), ["W", "GOOG", "ADR"])

    @patch("screener.breadth.BATCH_SIZE", 2)
    @patch("yfinance.download")
    def test_multi_batch_scan_aligns_sessions_and_weights_stocks_equally(self, download):
        dates = pd.bdate_range("2025-01-01", periods=52, name="Date")
        closes = pd.DataFrame({
            "A": range(1, 53), "B": range(1, 53), "C": range(52, 0, -1),
            "D": [1] * 52, "STALE": [2] * 51 + [None],
        }, index=dates)
        download.side_effect = [pd.concat({"Close": frame}, axis=1) for frame in (
            closes[["A", "B"]], closes[["C", "D"]], closes[["STALE"]].iloc[:-1],
        )]
        history, detail = scan_breadth(list(closes), lambda *_: None)
        expected, expected_detail = market_breadth(closes)
        pd.testing.assert_frame_equal(history, expected)
        pd.testing.assert_frame_equal(detail, expected_detail)
        self.assertEqual(history["Market health (%)"].iloc[-1], 50)

    def test_health_thresholds_and_coverage(self):
        for count, rating in [(4, "Very weak"), (5, "Weak"), (8, "Neutral"),
                              (12, "Strong"), (15, "Very strong")]:
            detail = pd.DataFrame({
                "Latest": [11] * count + [10] * (21 - count),
                "SMA 50": [10] * 20 + [None],
            })
            self.assertEqual(market_health(detail, 25), (rating, count, 20))
            self.assertIsNone(market_health(detail, 26)[0])

    def test_gaps_are_excluded_without_carrying_prices_forward(self):
        history, detail = market_breadth(pd.DataFrame({
            "UP": [9, 10, 11], "DOWN": [9, 10, 8], "FLAT": [10, 10, 10],
            "GAP": [10, None, 15], "STALE": [10, 9, None],
        }))
        self.assertEqual(history.iloc[-1].dropna().to_dict(), {
            "Advancing": 1, "Declining": 1, "Unchanged": 1, "Net advances": 0, "A/D line": 1,
            "Eligible stocks": 0,
        })
        self.assertEqual(detail.index.tolist(), ["UP", "FLAT", "DOWN"])
        self.assertEqual(detail.loc["DOWN", "Change (%)"], -20)

    def test_averages_require_complete_windows(self):
        history, detail = market_breadth(pd.DataFrame({
            "FULL": range(1, 201), "NEW": [None] * 180 + [10] * 20,
        }))
        self.assertEqual(len(history), 199)
        self.assertEqual(history.iloc[-1]["A/D line"], 199)
        self.assertEqual(detail.loc["FULL", "SMA 200"], 100.5)
        self.assertEqual(detail.loc["NEW", "SMA 20"], 10)
        self.assertTrue(pd.isna(detail.loc["NEW", "SMA 50"]))

    def test_no_overlap_is_not_reported_as_flat(self):
        with self.assertRaises(ValueError):
            market_breadth(pd.DataFrame({"A": [1, None], "B": [None, 2]}))

    def test_health_uses_prior_sessions_and_leaves_low_coverage_gaps(self):
        closes = pd.DataFrame({
            "UP": range(1, 53), "DOWN": range(52, 0, -1), "FLAT": [5] * 52,
            "LATE": [None, None] + list(range(1, 51)), "GAP": [8] * 50 + [None, 8],
        })
        history, detail = market_breadth(closes)
        health = history["Market health (%)"]
        self.assertTrue(health.loc[:48].isna().all())
        self.assertEqual(health.loc[49], 25)  # One above; four eligible.
        self.assertTrue(pd.isna(health.loc[50]))  # Three of five is below 80%.
        self.assertEqual(health.loc[51], 50)
        _, above, eligible = market_health(detail, 5)
        self.assertEqual(health.iloc[-1], 100 * above / eligible)

    def test_max_history_keeps_decades_after_initial_warmup(self):
        dates = pd.bdate_range("1980-01-02", "2026-01-02")
        history, _ = market_breadth(pd.DataFrame({"UP": range(1, len(dates) + 1)}, index=dates))
        self.assertEqual(history["Market health (%)"].first_valid_index(), dates[49])
        self.assertTrue(history.loc[dates[49]:, "Market health (%)"].eq(100).all())
        self.assertEqual(history.index[-1], dates[-1])
        self.assertEqual(history["A/D line"].iloc[0], 1)
