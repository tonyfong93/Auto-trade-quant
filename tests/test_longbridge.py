import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from longbridge.openapi import AdjustType, Period  # noqa: E402

from screener import data  # noqa: E402
from screener.backtest import backtest_day, finished_sessions  # noqa: E402
from screener.data import (  # noqa: E402
    HK_TZ,
    MARKET_TZ,
    LongbridgeProvider,
    longbridge_credentials,
    longbridge_symbol,
    market_timezone,
)
from screener.daytrade import DaySettings  # noqa: E402


def candle(moment, price=10.0, day=None, tz=HK_TZ, high=None, low=None, close=None, volume=100):
    stamp = pd.Timestamp(moment)
    if stamp.tzinfo is None and tz is not None:
        stamp = stamp.tz_localize(tz)
    return SimpleNamespace(
        timestamp=stamp.to_pydatetime(),
        open=price,
        high=price + 0.5 if high is None else high,
        low=price - 0.5 if low is None else low,
        close=price + 0.2 if close is None else close,
        volume=volume,
        turnover=0,
        trade_session=None,
        _day=day or stamp.date(),
    )


class FakeContext:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def history_candlesticks_by_date(self, symbol, period, adjust_type, start, end):
        self.calls.append(
            {"symbol": symbol, "period": period, "adjust": adjust_type, "start": start, "end": end}
        )
        return [row for row in self.rows if start <= row._day <= end]


def hk_schedule(day):
    morning = pd.date_range(f"{day} 09:30", f"{day} 11:58", freq="2min")
    afternoon = pd.date_range(f"{day} 13:00", f"{day} 15:58", freq="2min")
    return morning.append(afternoon)


class SymbolTest(unittest.TestCase):
    def test_bare_number_is_a_hong_kong_code(self):
        self.assertEqual(longbridge_symbol("100"), "100.HK")
        self.assertEqual(longbridge_symbol("0700"), "700.HK")

    def test_hkex_forms(self):
        for ticker in ("100.HK", "0100.HK", "HKEX:100", "hkex:0100"):
            self.assertEqual(longbridge_symbol(ticker), "100.HK", ticker)
        self.assertEqual(longbridge_symbol("700.hk"), "700.HK")
        self.assertEqual(longbridge_symbol("09988.HK"), "9988.HK")

    def test_us_forms(self):
        self.assertEqual(longbridge_symbol("AAPL"), "AAPL.US")
        self.assertEqual(longbridge_symbol("aapl.us"), "AAPL.US")

    def test_market_timezone(self):
        for ticker in ("100", "100.HK", "0100.HK", "HKEX:100"):
            self.assertEqual(market_timezone(ticker), HK_TZ, ticker)
        self.assertEqual(market_timezone("AAPL"), MARKET_TZ)


class CredentialsTest(unittest.TestCase):
    def test_missing_credentials_are_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(ValueError) as caught:
                    longbridge_credentials(Path(tmp) / ".env")

        for name in data.LONGBRIDGE_ENV:
            self.assertIn(name, str(caught.exception))

    def test_environment_wins_over_dotenv(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                'LONGBRIDGE_APP_KEY="file-key"\n'
                "export LONGBRIDGE_APP_SECRET=file-secret\n"
                "# comment\n"
                "LONGBRIDGE_ACCESS_TOKEN='file-token'\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"LONGBRIDGE_APP_KEY": "env-key"}, clear=True):
                self.assertEqual(
                    longbridge_credentials(path), ("env-key", "file-secret", "file-token")
                )


class LongbridgeProviderTest(unittest.TestCase):
    def provider(self, rows):
        context = FakeContext(rows)
        return context, LongbridgeProvider(context=context, min_interval=0.0)

    def test_daily_bars_follow_symbol_date_and_forward_adjustment(self):
        today = datetime.now(ZoneInfo(HK_TZ)).date()
        first, second = today - timedelta(days=2), today - timedelta(days=1)
        rows = [
            candle(first, 10.0, day=first),
            candle(second, 11.0, day=second),
        ]
        context, provider = self.provider(rows)
        frame = provider.prices("100", days=10)

        self.assertEqual(list(frame.columns), data.OHLCV)
        self.assertEqual([str(stamp.date()) for stamp in frame.index], [str(first), str(second)])
        self.assertEqual(frame["Open"].tolist(), [10.0, 11.0])
        self.assertIsNone(frame.index.tz)
        call = context.calls[0]
        self.assertEqual(
            (call["symbol"], call["period"], call["adjust"]),
            ("100.HK", Period.Day, AdjustType.ForwardAdjust),
        )
        self.assertLessEqual(call["start"], first)
        self.assertGreaterEqual(call["end"], second)

    def test_daily_history_pages_through_date_windows(self):
        today = datetime.now(ZoneInfo(HK_TZ)).date()
        days = [today - timedelta(days=offset) for offset in range(6, 0, -1)]
        rows = [candle(day, 10.0 + index, day=day) for index, day in enumerate(days)]
        context, provider = self.provider(rows)
        provider.daily_chunk_days = 3
        frame = provider.prices("100", days=10)

        self.assertEqual(len(context.calls), 4)
        for call in context.calls:
            self.assertGreaterEqual((call["end"] - call["start"]).days + 1, 1)
            self.assertLessEqual((call["end"] - call["start"]).days + 1, 3)
        for newer, older in zip(context.calls, context.calls[1:]):
            self.assertEqual(newer["start"], older["end"] + timedelta(days=1))
        self.assertEqual(len(frame), 6)
        self.assertEqual(frame["Open"].tolist(), [10.0 + index for index in range(6)])

    def test_hk_intraday_keeps_both_sessions_and_drops_auction_and_lunch(self):
        day = datetime.now(ZoneInfo(HK_TZ)).date() - timedelta(days=1)
        rows = [
            candle(f"{day} {stamp}", 10.0, day=day)
            for stamp in ("09:20", "09:30", "09:32", "11:58", "12:00", "13:00", "15:58", "16:00", "16:02")
        ]
        context, provider = self.provider(rows)
        frame = provider.intraday("100", days=10)

        self.assertEqual(
            [stamp.strftime("%H:%M") for stamp in frame.index],
            ["09:30", "09:32", "11:58", "13:00", "15:58"],
        )
        self.assertIsNone(frame.index.tz)
        call = context.calls[0]
        self.assertEqual(
            (call["symbol"], call["period"], call["adjust"]),
            ("100.HK", Period.Min_2, AdjustType.NoAdjust),
        )

    def test_hk_intraday_reads_utc_stamps_as_hong_kong_clock_time(self):
        day = datetime.now(ZoneInfo(HK_TZ)).date() - timedelta(days=1)
        # 01:30 UTC is 09:30 in Hong Kong.
        rows = [candle(f"{day} 01:30", 10.0, day=day, tz=timezone.utc)]
        _, provider = self.provider(rows)
        frame = provider.intraday("100", days=10)

        self.assertEqual(str(frame.index[0]), f"{day} 09:30:00")

    def test_naive_sdk_stamps_are_machine_local_time(self):
        # The SDK returns datetime.fromtimestamp(epoch) without a timezone, so
        # naive stamps are in this machine's timezone, not the exchange's.
        hk_day = datetime.now(ZoneInfo(HK_TZ)).date() - timedelta(days=1)
        hk_open = datetime.fromisoformat(f"{hk_day} 09:30").replace(tzinfo=ZoneInfo(HK_TZ))
        hk_rows = [candle(hk_open.astimezone().replace(tzinfo=None), day=hk_day, tz=None)]
        _, provider = self.provider(hk_rows)
        frame = provider.intraday("100", days=10)
        self.assertEqual(str(frame.index[0]), f"{hk_day} 09:30:00")

        us_day = datetime.now(ZoneInfo(MARKET_TZ)).date() - timedelta(days=1)
        us_open = datetime.fromisoformat(f"{us_day} 09:30").replace(tzinfo=ZoneInfo(MARKET_TZ))
        us_rows = [candle(us_open.astimezone().replace(tzinfo=None), 100.0, day=us_day, tz=None)]
        _, provider = self.provider(us_rows)
        frame = provider.intraday("AAPL", days=10)
        self.assertEqual(str(frame.index[0]), f"{us_day} 09:30:00")

    def test_naive_sdk_daily_stamps_keep_the_exchange_date(self):
        hk_day = datetime.now(ZoneInfo(HK_TZ)).date() - timedelta(days=1)
        hk_close = datetime.fromisoformat(f"{hk_day} 00:00").replace(tzinfo=ZoneInfo(HK_TZ))
        _, provider = self.provider(
            [candle(hk_close.astimezone().replace(tzinfo=None), day=hk_day, tz=None)]
        )
        frame = provider.prices("100", days=10)
        self.assertEqual(str(frame.index[0].date()), str(hk_day))

        us_day = datetime.now(ZoneInfo(MARKET_TZ)).date() - timedelta(days=1)
        us_close = datetime.fromisoformat(f"{us_day} 00:00").replace(tzinfo=ZoneInfo(MARKET_TZ))
        _, provider = self.provider(
            [candle(us_close.astimezone().replace(tzinfo=None), 100.0, day=us_day, tz=None)]
        )
        frame = provider.prices("AAPL", days=10)
        self.assertEqual(str(frame.index[0].date()), str(us_day))

    def test_us_ticker_keeps_new_york_hours(self):
        day = datetime.now(ZoneInfo(MARKET_TZ)).date() - timedelta(days=1)
        rows = [
            candle(f"{day} {stamp}", 100.0, day=day, tz=MARKET_TZ)
            for stamp in ("09:28", "09:30", "15:58", "16:00")
        ]
        context, provider = self.provider(rows)
        frame = provider.intraday("AAPL", days=10)

        self.assertEqual([stamp.strftime("%H:%M") for stamp in frame.index], ["09:30", "15:58"])
        self.assertEqual(context.calls[0]["symbol"], "AAPL.US")

    def test_intraday_history_pages_through_date_windows(self):
        today = datetime.now(ZoneInfo(HK_TZ)).date()
        days = [today - timedelta(days=offset) for offset in (2, 1)]
        rows = [candle(f"{day} 09:30", 10.0, day=day) for day in days]
        context, provider = self.provider(rows)
        provider.intraday_chunk_days = 1
        frame = provider.intraday("100", days=3)

        self.assertEqual(len(context.calls), 4)
        self.assertTrue(all(call["start"] == call["end"] for call in context.calls))
        self.assertEqual(len(frame), 2)

    def test_longer_range_reuses_older_windows(self):
        today = datetime.now(ZoneInfo(HK_TZ)).date()
        days = [today - timedelta(days=offset) for offset in range(1, 22)]
        rows = [candle(f"{day} 09:30", 10.0, day=day) for day in days]
        context, provider = self.provider(rows)

        first = provider.intraday("100", days=5)
        calls = len(context.calls)
        longer = provider.intraday("100", days=19)

        self.assertEqual(len(first), 5)
        self.assertEqual(len(longer), 19)
        # The window holding the latest days is reused; only older weeks are fetched.
        self.assertLessEqual(len(context.calls), calls + 2)
        self.assertTrue(longer.index.is_monotonic_increasing)

    def test_finished_windows_stay_cached_when_today_refreshes(self):
        today = datetime.now(ZoneInfo(HK_TZ)).date()
        yesterday = today - timedelta(days=1)
        rows = [
            candle(f"{today} 09:30", 10.0, day=today),
            candle(f"{yesterday} 09:30", 11.0, day=yesterday),
        ]
        context, provider = self.provider(rows)
        provider.intraday("100", days=10)
        calls = len(context.calls)
        # Age every cache entry well past the TTL, as after the user reads results.
        for key, (stamp, value) in list(provider._cache.items()):
            provider._cache[key] = (stamp - 10_000, value)

        provider.intraday("100", days=10)

        # Only the window that includes today is requested again.
        self.assertEqual(len(context.calls), calls + 1)

    def test_repeated_requests_are_cached(self):
        day = datetime.now(ZoneInfo(HK_TZ)).date() - timedelta(days=1)
        context, provider = self.provider([candle(f"{day} 09:30", 10.0, day=day)])

        first = provider.intraday("100", days=10)
        calls = len(context.calls)
        second = provider.intraday("100", days=10)

        self.assertEqual(len(context.calls), calls)
        self.assertTrue(first.equals(second))

    def test_fresh_intraday_refetches_only_the_window_with_today(self):
        today = datetime.now(ZoneInfo(HK_TZ)).date()
        rows = [
            candle(f"{today} 09:30", 10.0, day=today),
            candle(f"{today - timedelta(days=1)} 09:30", 11.0, day=today - timedelta(days=1)),
        ]
        context, provider = self.provider(rows)
        outdated = provider.intraday("100", days=10)
        calls = len(context.calls)

        context.rows.append(candle(f"{today} 09:32", 12.0, day=today, close=12.2))
        fresh = provider.intraday("100", days=10, fresh=True)

        self.assertEqual(len(context.calls), calls + 1)
        self.assertNotEqual(len(fresh), len(outdated))
        self.assertEqual(fresh["Close"].iloc[-1], 12.2)

    def test_fresh_daily_refetches_the_current_window(self):
        today = datetime.now(ZoneInfo(HK_TZ)).date()
        context, provider = self.provider([candle(f"{today} 10:00", 10.0, day=today)])
        provider.prices("100", days=10)
        calls = len(context.calls)

        context.rows.append(candle(f"{today} 11:00", 11.0, day=today))
        fresh = provider.prices("100", days=10, fresh=True)

        self.assertEqual(len(context.calls), calls + 1)
        # Both rows are today's daily bar; the fresh fetch replaces it.
        self.assertEqual(fresh["Open"].tolist(), [11.0])

    def test_no_data_raises_value_error(self):
        _, provider = self.provider([])
        with self.assertRaises(ValueError):
            provider.intraday("100", days=10)
        with self.assertRaises(ValueError):
            provider.prices("100", days=10)

    def test_options_chain_is_not_available(self):
        _, provider = self.provider([])
        with self.assertRaises(ValueError):
            provider.chain("100", spot=10.0, max_days=45)


class HKEXSessionTest(unittest.TestCase):
    def test_finished_sessions_use_hong_kong_clock(self):
        def session(day):
            stamps = pd.date_range(f"{day} 09:30", f"{day} 15:58", freq="2min")
            return pd.DataFrame(
                {"Open": 10.0, "High": 10.0, "Low": 10.0, "Close": 10.0, "Volume": 1}, index=stamps
            )

        bars = pd.concat([session("2026-12-24"), session("2026-12-28")])
        lunch_break = datetime(2026, 12, 28, 4, 0, tzinfo=timezone.utc)  # 12:00 in Hong Kong

        self.assertEqual(len(finished_sessions(bars, datetime(2026, 12, 28, 11), HK_TZ)), 1)
        self.assertEqual(len(finished_sessions(bars, datetime(2026, 12, 28, 16), HK_TZ)), 2)
        # 12:00 in Hong Kong is still 27 December in New York.
        self.assertEqual(len(finished_sessions(bars, lunch_break, market_timezone("100"))), 1)
        self.assertEqual(len(finished_sessions(bars, lunch_break, market_timezone("AAPL"))), 2)

    def test_hkex_day_trade_breaks_out_after_the_lunch_break(self):
        today = datetime.now(ZoneInfo(HK_TZ)).date()
        previous, day = today - timedelta(days=2), today - timedelta(days=1)
        stamps = hk_schedule(day)
        rows = [candle(stamp, 100.0, high=102.0, low=98.0, close=100.0, day=previous) for stamp in hk_schedule(previous)]
        for i, stamp in enumerate(stamps):
            if i < 40:
                rows.append(candle(stamp, 100.5, high=100.72, low=100.48, close=100.5 + 0.2 * (i % 2), day=day))
            elif i == 40:
                rows.append(candle(stamp, 100.7, high=100.9, low=100.6, close=101.0, day=day))
            elif i == 41:
                rows.append(candle(stamp, 101.0, high=109.0, low=100.9, close=108.6, day=day))
            else:
                rows.append(candle(stamp, 108.6, high=108.6, low=108.6, close=108.6, day=day))

        provider = LongbridgeProvider(context=FakeContext(rows), min_interval=0.0)
        bars = provider.intraday("100", days=5)
        (trade,) = backtest_day("100", bars, DaySettings())

        self.assertEqual(len(stamps), 165)
        self.assertEqual(len(bars), 330)
        self.assertEqual((trade["side"], trade["reason"]), ("long", "target"))
        self.assertEqual(trade["entry_time"], pd.Timestamp(f"{day} 10:52:00"))
        self.assertEqual(trade["exit_time"], pd.Timestamp(f"{day} 10:52:00"))
        self.assertEqual(trade["entry"], 101.0)
        self.assertAlmostEqual(trade["stop"], 100.48)
        self.assertAlmostEqual(trade["target"], 98 + 4 * 2.618)
        self.assertAlmostEqual(trade["return_pct"], (98 + 4 * 2.618 - 101) / 101 * 100)


if __name__ == "__main__":
    unittest.main()
