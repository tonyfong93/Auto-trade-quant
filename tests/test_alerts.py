import json
import os
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from screener import alerts  # noqa: E402


class AlertsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "signals.jsonl")

    def write_log(self, *entries):
        with open(self.path, "w", encoding="utf-8") as handle:
            for entry in entries:
                handle.write(entry if isinstance(entry, str) else json.dumps(entry))
                handle.write("\n")

    def test_missing_log_is_empty(self):
        frame = alerts.load_signals(self.path)

        self.assertTrue(frame.empty)
        self.assertEqual(list(frame.columns), alerts.COLUMNS)

    def test_bad_lines_are_skipped_and_times_are_utc(self):
        self.write_log(
            {
                "received_at": "2025-12-25T01:00:00+00:00",
                "ticker": "HKEX:700",
                "side": "buy",
                "bar_time": 1766620800000,
                "fib_1272": 12.72,
                "fib_1618": 16.18,
            },
            "not json",
            "[]",
            {
                "received_at": "2025-12-25T02:00:00+00:00",
                "ticker": "HKEX:700",
                "side": "sell",
                "bar_time": 1766624400000,
                "fib_1272": "13.5",
                "fib_1618": "17.5",
            },
        )

        frame = alerts.load_signals(self.path)

        self.assertEqual(list(frame["side"]), ["sell", "buy"])  # newest first
        self.assertEqual(frame["fib_1272"].tolist(), [13.5, 12.72])
        self.assertEqual(frame["bar_time"].iloc[1], pd.Timestamp(1766620800000, unit="ms", tz="UTC"))
        self.assertEqual(str(frame["received_at"].dt.tz), "UTC")

    def test_latest_by_ticker_keeps_newest_received(self):
        self.write_log(
            {
                "received_at": "2025-12-25T01:00:00+00:00",
                "ticker": "HKEX:700",
                "side": "buy",
                "bar_time": 1766620800000,
                "fib_1272": 1.0,
                "fib_1618": 2.0,
            },
            {
                "received_at": "2025-12-25T02:00:00+00:00",
                "ticker": "HKEX:9988",
                "side": "sell",
                "bar_time": 1766620800000,
                "fib_1272": 3.0,
                "fib_1618": 4.0,
            },
            {
                "received_at": "2025-12-25T03:00:00+00:00",
                "ticker": "HKEX:700",
                "side": "sell",
                "bar_time": 1766624400000,
                "fib_1272": 5.0,
                "fib_1618": 6.0,
            },
        )

        latest = alerts.latest_by_ticker(alerts.load_signals(self.path))

        self.assertEqual(len(latest), 2)
        self.assertEqual(sorted(latest["ticker"]), ["HKEX:700", "HKEX:9988"])
        by_ticker = latest.set_index("ticker")
        self.assertEqual(by_ticker.loc["HKEX:700", "side"], "sell")
        self.assertEqual(by_ticker.loc["HKEX:700", "fib_1618"], 6.0)
        self.assertEqual(by_ticker.loc["HKEX:9988", "side"], "sell")

    def test_latest_of_empty_frame_is_empty(self):
        frame = alerts.load_signals(self.path)

        self.assertTrue(alerts.latest_by_ticker(frame).empty)


if __name__ == "__main__":
    unittest.main()
