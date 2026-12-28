import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from screener import tradingview  # noqa: E402


def widget_settings(html):
    match = re.search(r"async>(\{.*\})</script>", html, re.S)
    return json.loads(match.group(1))


class WidgetSymbolTest(unittest.TestCase):
    def test_us_ticker_keeps_new_york_time(self):
        self.assertEqual(tradingview.widget_symbol("AAPL"), ("AAPL", "America/New_York"))
        self.assertEqual(tradingview.widget_symbol("BRK-B"), ("BRK.B", "America/New_York"))

    def test_hkex_prefix_uses_hong_kong_time(self):
        self.assertEqual(tradingview.widget_symbol("HKEX:700"), ("HKEX:700", "Asia/Hong_Kong"))
        self.assertEqual(tradingview.widget_symbol("hkex:9988"), ("HKEX:9988", "Asia/Hong_Kong"))

    def test_yahoo_hk_ticker_maps_to_tradingview_symbol(self):
        self.assertEqual(tradingview.widget_symbol("0700.HK"), ("HKEX:700", "Asia/Hong_Kong"))
        self.assertEqual(tradingview.widget_symbol("0005.HK"), ("HKEX:5", "Asia/Hong_Kong"))

    def test_bare_hkex_number_maps_to_tradingview_symbol(self):
        self.assertEqual(tradingview.widget_symbol("100"), ("HKEX:100", "Asia/Hong_Kong"))
        self.assertEqual(tradingview.widget_symbol("0005"), ("HKEX:5", "Asia/Hong_Kong"))

    def test_chart_html_sets_symbol_and_timezone(self):
        settings = widget_settings(tradingview.chart_html("0700.HK", "D", 560))

        self.assertEqual(settings["symbol"], "HKEX:700")
        self.assertEqual(settings["timezone"], "Asia/Hong_Kong")
        self.assertEqual(settings["height"], 528)


if __name__ == "__main__":
    unittest.main()
