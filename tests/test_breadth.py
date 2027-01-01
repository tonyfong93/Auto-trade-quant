import unittest
from unittest.mock import patch

import pandas as pd

from screener.breadth import _session_price, market_breadth, market_health, nasdaq_equities, scan_breadth


class BreadthTests(unittest.TestCase):
    @patch("yfinance.Ticker")
    @patch("yfinance.download")
    def test_recovery_keeps_daily_close_and_rejects_incompatible_prices(self, download, ticker):
        dates = pd.bdate_range(end="2026-12-31", periods=50)
        raw = pd.DataFrame(10.0, index=dates, columns=["DAILY", "QUOTE", "DIV", "BASIS"])
        raw.iloc[-1, 1:] = None
        adjusted = raw.copy()
        adjusted.loc[dates[-2], "BASIS"] = 9.5
        actions = pd.DataFrame(0.0, index=dates, columns=raw.columns)
        actions.loc[dates[-1], "DIV"] = 0.5
        download.return_value = pd.concat({"Close": raw, "Adj Close": adjusted, "Dividends": actions}, axis=1)
        ticker.return_value.history_metadata = {
            "regularMarketTime": int(pd.Timestamp("2026-12-31T21:00:01Z").timestamp()),
            "regularMarketPrice": 11,
        }
        ticker.return_value.history.return_value = pd.DataFrame()
        history, detail = scan_breadth(list(raw), lambda *_: None)
        ticker.assert_called_once_with("QUOTE")
        self.assertEqual(detail["Price source"].to_dict(), {"QUOTE": "Regular quote", "DAILY": "Daily close"})
        self.assertAlmostEqual(detail.at["QUOTE", "SMA 50"], 10.02)
        self.assertEqual(history.iloc[-1]["Advancing"], 1)
        self.assertEqual(history.iloc[-1]["Unchanged"], 1)

    def test_regular_quote_priority_and_intraday_session_boundaries(self):
        day = pd.Timestamp("2026-07-06")
        bars = pd.DataFrame({"Close": [20, 21, 22, 23, 24]}, index=pd.to_datetime([
            "2026-07-02 19:55", "2026-07-06 13:25", "2026-07-06 16:55",
            "2026-07-06 19:55", "2026-07-06 20:05",
        ], utc=True))
        meta = {"regularMarketTime": pd.Timestamp("2026-07-06T20:00:01Z"), "regularMarketPrice": 25}
        self.assertEqual(_session_price(day, meta, bars), (25, "Regular quote"))
        meta["regularMarketTime"] = pd.Timestamp("2026-07-02T20:00:00Z")
        self.assertEqual(_session_price(day, meta, bars), (23, "5-minute bar"))
        self.assertIsNone(_session_price(day, meta, bars.iloc[[0, 1, 4]]))
        meta["currentTradingPeriod"] = {"regular": {"end": pd.Timestamp("2026-07-06T17:00:00Z")}}
        self.assertEqual(_session_price(day, meta, bars), (22, "5-minute bar"))

    @patch("yfinance.Ticker")
    @patch("yfinance.download")
    def test_failed_quote_and_intraday_use_prior_session(self, download, ticker):
        dates = pd.date_range("2026-12-29", periods=3)
        raw = pd.DataFrame({"A": [9, 10, None]}, index=dates)
        download.return_value = pd.concat({"Close": raw, "Adj Close": raw}, axis=1)
        ticker.return_value.history.side_effect = TimeoutError()
        ticker.return_value.history_metadata = {}
        history, detail = scan_breadth(["A"], lambda *_: None)
        self.assertEqual(history.index[-1], dates[-2])
        self.assertEqual(detail.at["A", "Latest"], 10)
        self.assertNotIn("Price source", detail)

    @patch("screener.breadth.BATCH_SIZE", 1)
    @patch("yfinance.download")
    def test_empty_trailing_sessions_use_latest_prices_across_all_batches(self, download):
        dates = pd.bdate_range("2026-12-28", periods=5, name="Date")
        closes = pd.DataFrame({
            "A": [8, 9, None, None, None], "B": [12, 11, 10, None, None],
        }, index=dates)
        download.side_effect = [pd.concat({"Close": closes[[s]]}, axis=1) for s in closes]
        history, detail = scan_breadth(list(closes), lambda *_: None)
        self.assertEqual(history.index[-1], dates[2])
        self.assertEqual(pd.Timestamp(history.attrs["previous_session"]), dates[1])
        self.assertEqual(pd.Timestamp(history.attrs["last_returned"]), dates[4])
        self.assertEqual(history.iloc[-1]["Declining"], 1)
        self.assertEqual(detail.index.tolist(), ["B"])

    def test_empty_internal_session_is_not_skipped(self):
        with self.assertRaisesRegex(ValueError, "on both"):
            market_breadth(pd.DataFrame({"A": [10, None, 11]}))

    def test_no_usable_history_reports_why(self):
        with self.assertRaisesRegex(ValueError, "no closing prices"):
            market_breadth(pd.DataFrame({"A": [None, None]}))
        with self.assertRaisesRegex(ValueError, "only one session"):
            market_breadth(pd.DataFrame({"A": [10, None]}))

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
