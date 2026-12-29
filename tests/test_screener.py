import os
import sys
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from screener import options  # noqa: E402
from datetime import date, timedelta  # noqa: E402
from unittest import mock  # noqa: E402

from screener.data import (  # noqa: E402
    DemoProvider,
    MassiveProvider,
    NotEntitledError,
    TradierProvider,
    clean_chain,
)
from screener.daytrade import DaySettings, evaluate_day, split_sessions  # noqa: E402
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


class TradierProviderTest(unittest.TestCase):
    near = (date.today() + timedelta(days=10)).isoformat()
    far = (date.today() + timedelta(days=200)).isoformat()

    def provider(self, responses):
        self.calls = []

        def fetch(path, params):
            self.calls.append((path, params))
            return responses[path]

        return TradierProvider(fetch=fetch)

    def test_prices_are_parsed_and_sorted(self):
        provider = self.provider(
            {
                "/markets/history": {
                    "history": {
                        "day": [
                            {"date": "2026-12-23", "open": 11, "high": 13, "low": 10, "close": 12, "volume": 500},
                            {"date": "2026-12-22", "open": 10, "high": 12, "low": 9, "close": 11, "volume": 400},
                        ]
                    }
                }
            }
        )
        prices = provider.prices("AAPL")

        self.assertEqual(prices["Close"].tolist(), [11, 12])
        self.assertEqual(list(prices.columns), ["Open", "High", "Low", "Close", "Volume"])
        self.assertEqual(self.calls[0][1]["symbol"], "AAPL")

    def test_prices_handle_single_day_and_empty_history(self):
        single = {"date": "2026-12-23", "open": 11, "high": 13, "low": 10, "close": 12, "volume": 500}
        prices = self.provider({"/markets/history": {"history": {"day": single}}}).prices("AAPL")
        self.assertEqual(len(prices), 1)

        with self.assertRaises(ValueError):
            self.provider({"/markets/history": {"history": None}}).prices("NOPE")

    def test_chain_uses_expiries_in_range_and_reads_iv_and_open_interest(self):
        provider = self.provider(
            {
                "/markets/options/expirations": {"expirations": {"date": [self.near, self.far]}},
                "/markets/options/chains": {
                    "options": {
                        "option": [
                            {"strike": 100, "option_type": "call", "open_interest": 50, "greeks": {"mid_iv": 0.3}},
                            {"strike": 95, "option_type": "put", "open_interest": 20, "greeks": {"mid_iv": 0.0, "smv_vol": 0.4}},
                            {"strike": 105, "option_type": "call", "open_interest": 0, "greeks": {"mid_iv": 0.3}},
                            {"strike": 90, "option_type": "put", "open_interest": 10, "greeks": None},
                        ]
                    }
                },
            }
        )
        chain = provider.chain("AAPL", spot=100, max_days=45)

        chain_calls = [params for path, params in self.calls if path == "/markets/options/chains"]
        self.assertEqual([params["expiration"] for params in chain_calls], [self.near])
        self.assertEqual(chain_calls[0]["greeks"], "true")
        self.assertEqual(chain["strike"].tolist(), [100, 95, 90])
        self.assertEqual(chain["is_call"].tolist(), [True, False, False])
        self.assertEqual(chain["iv"].tolist(), [0.3, 0.4, 0.35])
        self.assertAlmostEqual(chain["t"].iloc[0], 11 / 365)

    def test_chain_is_empty_when_ticker_has_no_options(self):
        provider = self.provider({"/markets/options/expirations": {"expirations": None}})
        self.assertTrue(provider.chain("AAPL", spot=100, max_days=45).empty)

    def test_missing_token_gives_clear_error(self):
        with mock.patch.dict(os.environ, {"TRADIER_TOKEN": ""}):
            with self.assertRaisesRegex(ValueError, "TRADIER_TOKEN is not set"):
                TradierProvider().prices("AAPL")


class MassiveProviderTest(unittest.TestCase):
    base = "https://api.massive.com"
    near = (date.today() + timedelta(days=10)).isoformat()

    def contract(self, strike, kind, oi, iv, expiry=None):
        return {
            "details": {"strike_price": strike, "contract_type": kind, "expiration_date": expiry or self.near},
            "open_interest": oi,
            "implied_volatility": iv,
        }

    def provider(self, responses, fallback=None):
        self.calls = []

        def fetch(url, params):
            self.calls.append((url, params))
            response = responses[url]
            if isinstance(response, Exception):
                raise response
            return response

        return MassiveProvider(fetch=fetch, fallback=fallback)

    def prices_url(self, ticker):
        today = date.today()
        start = (today - timedelta(days=365)).isoformat()
        return f"{self.base}/v2/aggs/ticker/{ticker}/range/1/day/{start}/{today.isoformat()}"

    def test_prices_are_parsed(self):
        bars_ = [
            {"t": 1766361600000, "o": 10, "h": 12, "l": 9, "c": 11, "v": 400},
            {"t": 1766448000000, "o": 11, "h": 13, "l": 10, "c": 12, "v": 500},
        ]
        prices = self.provider({self.prices_url("AAPL"): {"results": bars_}}).prices("AAPL")

        self.assertEqual(prices["Close"].tolist(), [11, 12])
        self.assertEqual(str(prices.index[0].date()), "2025-12-22")
        self.assertEqual(self.calls[0][1]["adjusted"], "true")

    def test_prices_fall_back_when_plan_does_not_cover_them(self):
        fallback = mock.Mock()
        fallback.prices.return_value = "yahoo prices"
        provider = self.provider({self.prices_url("AAPL"): NotEntitledError("no")}, fallback)

        self.assertEqual(provider.prices("AAPL"), "yahoo prices")
        fallback.prices.assert_called_once_with("AAPL", 365, fresh=False)

    def test_prices_raise_when_empty(self):
        with self.assertRaises(ValueError):
            self.provider({self.prices_url("NOPE"): {"status": "OK"}}).prices("NOPE")

    def test_chain_follows_pagination_and_reads_contracts(self):
        first = f"{self.base}/v3/snapshot/options/AAPL"
        second = f"{self.base}/v3/snapshot/options/AAPL?cursor=abc"
        far = (date.today() + timedelta(days=300)).isoformat()
        provider = self.provider(
            {
                first: {
                    "results": [
                        self.contract(100, "call", 50, 0.3),
                        self.contract(95, "put", 20, 0.4),
                        self.contract(105, "call", 30, 0.3, expiry=far),
                    ],
                    "next_url": second,
                },
                second: {"results": [self.contract(110, "call", 5, None), {"details": {}}]},
            }
        )
        chain = provider.chain("AAPL", spot=100, max_days=45)

        self.assertEqual([url for url, _ in self.calls], [first, second])
        self.assertEqual(self.calls[0][1]["limit"], 250)
        self.assertEqual(self.calls[0][1]["expiration_date.gte"], date.today().isoformat())
        self.assertIsNone(self.calls[1][1])
        self.assertEqual(chain["strike"].tolist(), [100, 95, 110])
        self.assertEqual(chain["is_call"].tolist(), [True, False, True])
        self.assertEqual(chain["iv"].tolist(), [0.3, 0.4, 0.35])
        self.assertAlmostEqual(chain["t"].iloc[0], 11 / 365)

    def test_chain_is_empty_without_contracts(self):
        provider = self.provider({f"{self.base}/v3/snapshot/options/AAPL": {"results": []}})
        self.assertTrue(provider.chain("AAPL", spot=100, max_days=45).empty)

    def test_key_is_required_and_never_sent_to_another_host(self):
        with mock.patch.dict(os.environ, {"MASSIVE_API_KEY": ""}):
            with self.assertRaisesRegex(ValueError, "MASSIVE_API_KEY is not set"):
                MassiveProvider().chain("AAPL", spot=100, max_days=45)
        with mock.patch.dict(os.environ, {"MASSIVE_API_KEY": "k"}):
            os.environ.pop("MASSIVE_BASE_URL", None)
            for url in ("https://evil.example/v3/x", "https://api.massive.com.evil.example/x"):
                with self.assertRaisesRegex(ValueError, "unexpected host"):
                    MassiveProvider()._http_get(url, None)


def session(day, closes, wick=0.0):
    """2-minute bars from 09:30 whose open is the previous close."""
    closes = [float(value) for value in closes]
    opens = [closes[0]] + closes[:-1]
    return pd.DataFrame(
        {
            "Open": opens,
            "High": [max(o, c) + wick for o, c in zip(opens, closes)],
            "Low": [min(o, c) - wick for o, c in zip(opens, closes)],
            "Close": closes,
        },
        index=pd.date_range(f"{day} 09:30", periods=len(closes), freq="2min"),
    )


class DayTradeTest(unittest.TestCase):
    # Yesterday: high 102, low 98, close 100.
    previous = session("2026-12-22", [100, 102, 98, 100])

    def today(self, closes):
        return session("2026-12-23", closes)

    def test_gap_up_projects_upward_target(self):
        row = evaluate_day(self.previous, self.today([100.5, 100.6]))

        self.assertEqual(row["direction"], "up")
        self.assertAlmostEqual(row["target"], 98 + 4 * 2.618)
        self.assertAlmostEqual(row["gap_pct"], 0.5)
        self.assertTrue(row["signal"])
        self.assertAlmostEqual(row["to_target_pct"], (row["target"] - 100.6) / 100.6 * 100)

    def test_gap_down_projects_downward_target(self):
        row = evaluate_day(self.previous, self.today([99.5, 99.4]))

        self.assertEqual(row["direction"], "down")
        self.assertAlmostEqual(row["target"], 102 - 4 * 2.618)
        self.assertTrue(row["signal"])

    def test_since_open_compares_last_price_with_todays_open(self):
        up = evaluate_day(self.previous, self.today([100.5, 99, 102.51]))
        down = evaluate_day(self.previous, self.today([100.5, 101, 99.495]))

        self.assertAlmostEqual(up["since_open_pct"], 2.0)
        self.assertAlmostEqual(down["since_open_pct"], -1.0)

    def test_no_signal_when_open_gap_exceeds_limit(self):
        self.assertFalse(evaluate_day(self.previous, self.today([101.5]))["signal"])
        self.assertFalse(evaluate_day(self.previous, self.today([98.5]))["signal"])
        self.assertTrue(evaluate_day(self.previous, self.today([101.0]))["signal"])
        self.assertTrue(
            evaluate_day(self.previous, self.today([101.5]), DaySettings(max_gap_pct=2))["signal"]
        )

    def test_no_signal_when_open_already_reached_target(self):
        tight = session("2026-12-22", [100.1, 100.2, 100.0, 100.1])
        up = evaluate_day(tight, self.today([100.6]))
        down = evaluate_day(tight, self.today([99.6]))

        for row in (up, down):
            self.assertTrue(row["gap_ok"])
            self.assertTrue(row["reached_at_open"])
            self.assertFalse(row["signal"])

    def test_flat_open_has_no_direction_or_signal(self):
        row = evaluate_day(self.previous, self.today([100, 100.2]))

        self.assertIsNone(row["direction"])
        self.assertIsNone(row["target"])
        self.assertFalse(row["signal"])

    def test_breakout_ready_needs_enough_candles_in_a_narrow_band(self):
        narrow = [100.5 + 0.2 * (i % 2) for i in range(40)]
        wide = narrow[:-1] + [103.0]

        wait = DaySettings(min_candles=40)

        self.assertTrue(evaluate_day(self.previous, self.today(narrow), wait)["breakout_ready"])
        self.assertFalse(evaluate_day(self.previous, self.today(narrow[:39]), wait)["breakout_ready"])
        self.assertTrue(evaluate_day(self.previous, self.today(narrow[:1]))["breakout_ready"])
        self.assertFalse(evaluate_day(self.previous, self.today(wide))["breakout_ready"])
        self.assertTrue(
            evaluate_day(self.previous, self.today(wide), DaySettings(max_band_pct=3))["breakout_ready"]
        )

    def test_split_sessions_returns_last_two_days(self):
        bars_ = pd.concat(
            [session("2026-12-21", [1, 2]), session("2026-12-22", [3, 4, 5]), session("2026-12-23", [6])]
        )
        previous, today = split_sessions(bars_)

        self.assertEqual(previous["Close"].tolist(), [3, 4, 5])
        self.assertEqual(today["Close"].tolist(), [6])
        with self.assertRaises(ValueError):
            split_sessions(session("2026-12-23", [1, 2]))


class IntradayProviderTest(unittest.TestCase):
    def test_tradier_one_minute_bars_become_two_minute(self):
        def bar(time, o, h, l, c):
            return {"time": time, "open": o, "high": h, "low": l, "close": c, "volume": 10}

        rows = [
            bar("2026-12-23T09:30:00", 10, 11, 9.5, 10.5),
            bar("2026-12-23T09:31:00", 10.5, 12, 10, 11),
            bar("2026-12-23T09:32:00", 11, 11.5, 10.8, 11.2),
        ]
        provider = TradierProvider(fetch=lambda path, params: {"series": {"data": rows}})
        frame = provider.intraday("AAPL")

        self.assertEqual([str(stamp.time()) for stamp in frame.index], ["09:30:00", "09:32:00"])
        self.assertEqual(frame.iloc[0][["Open", "High", "Low", "Close", "Volume"]].tolist(), [10, 12, 9.5, 11, 20])

        empty = TradierProvider(fetch=lambda path, params: {"series": None})
        with self.assertRaises(ValueError):
            empty.intraday("AAPL")

    def test_massive_converts_to_new_york_time_and_drops_extended_hours(self):
        def bar(stamp, close):
            millis = int(pd.Timestamp(stamp, tz="America/New_York").timestamp() * 1000)
            return {"t": millis, "o": close, "h": close, "l": close, "c": close, "v": 5}

        results = [
            bar("2026-12-23 09:28", 1),
            bar("2026-12-23 09:30", 2),
            bar("2026-12-23 15:58", 3),
            bar("2026-12-23 16:00", 4),
        ]
        provider = MassiveProvider(fetch=lambda url, params: {"results": results})
        frame = provider.intraday("AAPL")

        self.assertEqual(frame["Close"].tolist(), [2, 3])
        self.assertEqual(str(frame.index[0]), "2026-12-23 09:30:00")

    def test_massive_falls_back_when_plan_lacks_intraday_prices(self):
        def fetch(url, params):
            raise NotEntitledError("no")

        fallback = mock.Mock()
        fallback.intraday.return_value = "yahoo bars"

        self.assertEqual(MassiveProvider(fetch=fetch, fallback=fallback).intraday("AAPL"), "yahoo bars")

    def test_demo_intraday_feeds_the_day_trade_rules(self):
        previous, today = split_sessions(DemoProvider().intraday("DEMO"))
        row = evaluate_day(previous, today)

        self.assertEqual(len(previous), 195)
        self.assertEqual(row["candles"], len(today))
        self.assertEqual(str(today.index[0].time()), "09:30:00")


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
