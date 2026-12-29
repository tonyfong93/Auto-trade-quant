"""Price and options-chain sources for the screener."""

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

CHAIN_COLUMNS = ["strike", "t", "iv", "oi", "is_call"]
MIN_IV = 0.01
OHLCV = ["Open", "High", "Low", "Close", "Volume"]
MARKET_TZ = "America/New_York"
HK_TZ = "Asia/Hong_Kong"


def market_timezone(ticker):
    """Exchange timezone of a ticker.

    HKEX:700, 0700.HK and bare HK numbers such as 100 are Hong Kong; anything
    else, such as AAPL, is New York.
    """
    code = str(ticker).strip().upper()
    if code.startswith("HKEX:") or code.endswith(".HK") or code.isdigit():
        return HK_TZ
    return MARKET_TZ


def regular_session(frame, tz=MARKET_TZ):
    """Keep regular trading hours, with the index as the market's clock time.

    US sessions run 09:30-16:00 New York time. HKEX sessions run 09:30-12:00
    and 13:00-16:00 Hong Kong time, with a lunch break in between.
    """
    if getattr(frame.index, "tz", None) is not None:
        frame = frame.tz_convert(tz).tz_localize(None)
    if tz == HK_TZ:
        morning = frame.between_time("09:30", "11:59")
        afternoon = frame.between_time("13:00", "15:59")
        return pd.concat([morning, afternoon])
    return frame.between_time("09:30", "15:59")


def to_two_minute(frame):
    return (
        frame.resample("2min")
        .agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"})
        .dropna()
    )


def clean_chain(frames, spot):
    """Combine raw contract frames into a usable chain.

    Drops contracts with no open interest or strikes far from spot, and
    replaces missing or implausibly low implied volatility with the median.
    """
    if not frames:
        return pd.DataFrame(columns=CHAIN_COLUMNS)
    chain = pd.concat(frames, ignore_index=True)[CHAIN_COLUMNS]
    chain["oi"] = pd.to_numeric(chain["oi"], errors="coerce").fillna(0.0)
    chain["iv"] = pd.to_numeric(chain["iv"], errors="coerce")
    chain = chain[
        (chain["oi"] > 0) & chain["strike"].between(spot * 0.5, spot * 1.5)
    ].copy()
    valid = chain["iv"] >= MIN_IV
    if not valid.any():
        return chain.iloc[0:0]
    chain.loc[~valid, "iv"] = chain.loc[valid, "iv"].median()
    return chain.reset_index(drop=True)


class YahooProvider:
    """Delayed, unofficial Yahoo Finance data via yfinance."""

    name = "Yahoo Finance"

    def prices(self, ticker, days=365, fresh=False, progress=None):
        import yfinance as yf

        frame = yf.Ticker(ticker).history(
            start=date.today() - timedelta(days=days), interval="1d", auto_adjust=True
        )
        if frame.empty:
            raise ValueError("no price data")
        return frame[["Open", "High", "Low", "Close", "Volume"]].dropna()

    def intraday(self, ticker, days=7, fresh=False, progress=None):
        import yfinance as yf

        # Yahoo only serves 2-minute bars for the last 60 days.
        start = date.today() - timedelta(days=min(days, 59))
        frame = yf.Ticker(ticker).history(start=start, interval="2m", auto_adjust=True)
        if frame.empty:
            raise ValueError("no intraday data")
        return regular_session(frame[OHLCV].dropna(), market_timezone(ticker))

    def chain(self, ticker, spot, max_days):
        import yfinance as yf

        handle = yf.Ticker(ticker)
        today = date.today()
        frames = []
        for expiry in handle.options:
            days = (date.fromisoformat(expiry) - today).days
            if days < 0 or days > max_days:
                continue
            data = handle.option_chain(expiry)
            for contracts, is_call in ((data.calls, True), (data.puts, False)):
                frames.append(
                    pd.DataFrame(
                        {
                            "strike": contracts["strike"],
                            "t": (days + 1) / 365.0,
                            "iv": contracts["impliedVolatility"],
                            "oi": contracts["openInterest"],
                            "is_call": is_call,
                        }
                    )
                )
        return clean_chain(frames, spot)


def _as_list(value):
    """Tradier returns a bare item instead of a list when there is only one."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


class TradierProvider:
    """Tradier market data. Needs an API token in TRADIER_TOKEN.

    Set TRADIER_SANDBOX=1 when the token is a sandbox (delayed data) token.
    """

    name = "Tradier"

    def __init__(self, fetch=None):
        self._fetch = fetch or self._http_get

    def _http_get(self, path, params):
        token = os.environ.get("TRADIER_TOKEN", "").strip()
        if not token:
            raise ValueError("TRADIER_TOKEN is not set")
        sandbox = os.environ.get("TRADIER_SANDBOX", "").strip().lower() in ("1", "true", "yes")
        host = "sandbox.tradier.com" if sandbox else "api.tradier.com"
        request = urllib.request.Request(
            f"https://{host}/v1{path}?{urllib.parse.urlencode(params)}",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code == 401:
                raise ValueError("Tradier rejected the token (check TRADIER_SANDBOX)") from None
            raise ValueError(f"Tradier returned HTTP {error.code}") from None

    def prices(self, ticker, days=365, fresh=False, progress=None):
        today = date.today()
        payload = self._fetch(
            "/markets/history",
            {
                "symbol": ticker,
                "interval": "daily",
                "start": (today - timedelta(days=days)).isoformat(),
                "end": today.isoformat(),
            },
        )
        rows = _as_list((payload.get("history") or {}).get("day"))
        if not rows:
            raise ValueError("no price data")
        frame = pd.DataFrame(rows)
        frame.index = pd.to_datetime(frame["date"])
        frame = frame.rename(
            columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"}
        )[["Open", "High", "Low", "Close", "Volume"]]
        return frame.apply(pd.to_numeric, errors="coerce").dropna().sort_index()

    def intraday(self, ticker, days=7, fresh=False, progress=None):
        today = date.today()
        days = min(days, 19)  # Tradier keeps about 20 days of 1-minute bars.
        payload = self._fetch(
            "/markets/timesales",
            {
                "symbol": ticker,
                "interval": "1min",
                "start": f"{(today - timedelta(days=days)).isoformat()} 09:30",
                "end": f"{today.isoformat()} 16:00",
                "session_filter": "open",
            },
        )
        rows = _as_list((payload.get("series") or {}).get("data"))
        if not rows:
            raise ValueError("no intraday data")
        frame = pd.DataFrame(rows)
        frame.index = pd.to_datetime(frame["time"])
        frame = frame.rename(
            columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"}
        )[OHLCV]
        frame = frame.apply(pd.to_numeric, errors="coerce").dropna().sort_index()
        return to_two_minute(regular_session(frame))

    def chain(self, ticker, spot, max_days):
        payload = self._fetch("/markets/options/expirations", {"symbol": ticker})
        today = date.today()
        frames = []
        for expiry in _as_list((payload.get("expirations") or {}).get("date")):
            days = (date.fromisoformat(expiry) - today).days
            if days < 0 or days > max_days:
                continue
            data = self._fetch(
                "/markets/options/chains",
                {"symbol": ticker, "expiration": expiry, "greeks": "true"},
            )
            rows = []
            for contract in _as_list((data.get("options") or {}).get("option")):
                greeks = contract.get("greeks") or {}
                rows.append(
                    {
                        "strike": contract.get("strike"),
                        "t": (days + 1) / 365.0,
                        "iv": greeks.get("mid_iv") or greeks.get("smv_vol"),
                        "oi": contract.get("open_interest"),
                        "is_call": contract.get("option_type") == "call",
                    }
                )
            if rows:
                frames.append(pd.DataFrame(rows))
        return clean_chain(frames, spot)


class NotEntitledError(ValueError):
    """The API key's plan does not cover the request, or its rate limit was hit."""


class MassiveProvider:
    """Massive (formerly Polygon.io) market data. Needs MASSIVE_API_KEY.

    Options data comes from the chain snapshot, which needs a paid options
    plan. Daily prices are tried on Massive first and fall back to Yahoo
    Finance when the plan does not cover stock prices or is rate limited.
    """

    name = "Massive"
    max_pages = 40

    def __init__(self, fetch=None, fallback=None):
        self._fetch = fetch or self._http_get
        self._fallback = fallback or YahooProvider()

    @staticmethod
    def _base_url():
        return os.environ.get("MASSIVE_BASE_URL", "https://api.massive.com").rstrip("/")

    def _http_get(self, url, params):
        key = os.environ.get("MASSIVE_API_KEY", "").strip()
        if not key:
            raise ValueError("MASSIVE_API_KEY is not set")
        # Pagination links come from the response, so never follow one elsewhere.
        if not url.startswith(self._base_url() + "/"):
            raise ValueError("refusing to send the API key to an unexpected host")
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        request = urllib.request.Request(
            url, headers={"Authorization": f"Bearer {key}", "Accept": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as error:
            if error.code == 401:
                raise ValueError("Massive rejected the API key") from None
            if error.code == 403:
                raise NotEntitledError("the Massive plan does not include this data") from None
            if error.code == 429:
                raise NotEntitledError("Massive rate limit reached") from None
            raise ValueError(f"Massive returned HTTP {error.code}") from None

    def _bars(self, url, params, progress=None):
        results = []
        for page in range(1, self.max_pages + 1):
            payload = self._fetch(url, params)
            results.extend(payload.get("results") or [])
            url, params = payload.get("next_url"), None
            if progress:
                progress(len(results), page)
            if not url:
                break
        return results

    def prices(self, ticker, days=365, fresh=False, progress=None):
        today = date.today()
        start = (today - timedelta(days=days)).isoformat()
        symbol = urllib.parse.quote(ticker, safe="")
        try:
            results = self._bars(
                f"{self._base_url()}/v2/aggs/ticker/{symbol}/range/1/day/{start}/{today.isoformat()}",
                {"adjusted": "true", "sort": "asc", "limit": 5000},
                progress,
            )
        except NotEntitledError:
            return self._fallback.prices(ticker, days, fresh=fresh)
        if not results:
            raise ValueError("no price data")
        frame = pd.DataFrame(results)
        frame.index = pd.to_datetime(frame["t"], unit="ms")
        frame = frame.rename(
            columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"}
        )[["Open", "High", "Low", "Close", "Volume"]]
        return frame.apply(pd.to_numeric, errors="coerce").dropna().sort_index()

    def intraday(self, ticker, days=7, fresh=False, progress=None):
        today = date.today()
        start = (today - timedelta(days=days)).isoformat()
        symbol = urllib.parse.quote(ticker, safe="")
        try:
            results = self._bars(
                f"{self._base_url()}/v2/aggs/ticker/{symbol}/range/2/minute/{start}/{today.isoformat()}",
                {"adjusted": "true", "sort": "asc", "limit": 50000},
                progress,
            )
        except NotEntitledError:
            return self._fallback.intraday(ticker, days, fresh=fresh)
        if not results:
            raise ValueError("no intraday data")
        frame = pd.DataFrame(results)
        frame.index = pd.to_datetime(frame["t"], unit="ms", utc=True)
        frame = frame.rename(
            columns={"o": "Open", "h": "High", "l": "Low", "c": "Close", "v": "Volume"}
        )[OHLCV]
        frame = frame.apply(pd.to_numeric, errors="coerce").dropna().sort_index()
        return regular_session(frame, market_timezone(ticker))

    def chain(self, ticker, spot, max_days):
        today = date.today()
        url = f"{self._base_url()}/v3/snapshot/options/{urllib.parse.quote(ticker, safe='')}"
        params = {
            "expiration_date.gte": today.isoformat(),
            "expiration_date.lte": (today + timedelta(days=max_days)).isoformat(),
            "limit": 250,
        }
        rows = []
        for _ in range(self.max_pages):
            payload = self._fetch(url, params)
            for contract in payload.get("results") or []:
                details = contract.get("details") or {}
                expiry = details.get("expiration_date")
                if not expiry or details.get("strike_price") is None:
                    continue
                days = (date.fromisoformat(expiry) - today).days
                if days < 0 or days > max_days:
                    continue
                rows.append(
                    {
                        "strike": details["strike_price"],
                        "t": (days + 1) / 365.0,
                        "iv": contract.get("implied_volatility"),
                        "oi": contract.get("open_interest"),
                        "is_call": details.get("contract_type") == "call",
                    }
                )
            url, params = payload.get("next_url"), None
            if not url:
                break
        return clean_chain([pd.DataFrame(rows)] if rows else [], spot)


LONGBRIDGE_ENV = ("LONGBRIDGE_APP_KEY", "LONGBRIDGE_APP_SECRET", "LONGBRIDGE_ACCESS_TOKEN")


def _env_file():
    """The .env file in the project folder (next to dashboard.py)."""
    return Path(__file__).resolve().parent.parent / ".env"


def _read_dotenv(path):
    """Read KEY=VALUE pairs from a .env file; return {} when it is missing."""
    try:
        lines = Path(path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    values = {}
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        name = name.strip()
        if name.startswith("export "):
            name = name[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[name] = value
    return values


def longbridge_credentials(path=None):
    """Return (app_key, app_secret, access_token) for the Longbridge OpenAPI.

    Values come from the environment, falling back to a .env file (the
    project's .env by default). Raises ValueError when something is missing.
    """
    file_values = _read_dotenv(path or _env_file())
    values = [
        os.environ.get(name, "").strip() or file_values.get(name, "").strip()
        for name in LONGBRIDGE_ENV
    ]
    if not all(values):
        missing = ", ".join(name for name, value in zip(LONGBRIDGE_ENV, values) if not value)
        raise ValueError(f"Longbridge needs {missing}: set them as environment variables or in .env")
    return tuple(values)


def longbridge_symbol(ticker):
    """Map a dashboard ticker to Longbridge's code.region form.

    HKEX:100, 0100.HK and 100.HK all become 100.HK, and a bare number such as
    100 is a Hong Kong code too. A bare name such as AAPL is a US code.
    """
    code = str(ticker).strip().upper()
    if code.startswith("HKEX:"):
        code = code[len("HKEX:"):] + ".HK"
    prefix, dot, region = code.rpartition(".")
    if dot and region in ("HK", "US", "CN", "SG"):
        if region == "HK":
            prefix = prefix.lstrip("0") or "0"
        return f"{prefix}.{region}"
    if code.isdigit():
        return f"{code.lstrip('0') or '0'}.HK"
    return f"{code}.US"


class LongbridgeProvider:
    """Longbridge OpenAPI market data for HKEX and US stocks.

    Needs an OpenAPI application's App Key, App Secret and Access Token in the
    environment or in the project's .env file (see longbridge_credentials).
    HKEX tickers can be written 100, 100.HK, 0100.HK or HKEX:100; US tickers
    AAPL or AAPL.US. Daily and 2-minute bars are fetched in date windows small
    enough to stay under the 1000 bars per request limit.
    """

    name = "Longbridge"
    daily_chunk_days = 1095  # about 750 trading days, under the 1000 bar limit
    intraday_chunk_days = 7  # at most 5 sessions = under the 1000 bar limit
    daily_ttl = 900  # seconds a fetched daily history stays cached
    intraday_ttl = 60  # seconds a fetched 2-minute history stays cached

    def __init__(self, context=None, min_interval=0.52):
        self._context = context
        # 60 requests per 30 seconds: leave a small margin between requests.
        self._min_interval = min_interval
        self._last_call = 0.0
        self._cache = {}

    def _context_or_create(self):
        if self._context is None:
            from longbridge.openapi import Config, OpenApiException, QuoteContext

            app_key, app_secret, access_token = longbridge_credentials()
            config = Config.from_apikey(
                app_key, app_secret, access_token, enable_print_quote_packages=False
            )
            try:
                self._context = QuoteContext(config)
            except OpenApiException as error:
                raise ValueError(f"Longbridge: {error}") from None
        return self._context

    def _request(self, call):
        """Run one API call with spacing, retrying once when rate limited."""
        from longbridge.openapi import OpenApiException

        for attempt in range(2):
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()
            try:
                return call()
            except OpenApiException as error:
                if attempt == 0 and error.code == 301606:
                    time.sleep(2.0)
                    continue
                raise ValueError(f"Longbridge: {error}") from None

    def _cached(self, key, ttl, build, fresh=False):
        now = time.monotonic()
        hit = self._cache.get(key)
        if not fresh and hit is not None and now - hit[0] < ttl:
            return hit[1].copy()
        value = build()
        self._cache[key] = (now, value)
        return value.copy()

    @staticmethod
    def _bars(rows, tz):
        """Longbridge candlesticks as an OHLCV frame in market clock time.

        The SDK converts each bar's epoch timestamp to a naive datetime in the
        machine's local timezone (like datetime.fromtimestamp without tzinfo).
        Naive stamps are therefore read as local time and converted to the
        exchange's timezone; stamps that carry a timezone are converted as-is.
        """
        if not rows:
            return pd.DataFrame(columns=OHLCV, index=pd.DatetimeIndex([]))
        zone = ZoneInfo(tz)
        stamps = []
        for row in rows:
            moment = row.timestamp
            if moment.tzinfo is None:
                moment = moment.astimezone()  # attach the machine's local offset
            stamps.append(pd.Timestamp(moment).tz_convert(zone).tz_localize(None))
        frame = pd.DataFrame(
            {
                "Open": [float(row.open) for row in rows],
                "High": [float(row.high) for row in rows],
                "Low": [float(row.low) for row in rows],
                "Close": [float(row.close) for row in rows],
                "Volume": [float(row.volume) for row in rows],
            },
            index=pd.DatetimeIndex(stamps, name=None),
        )
        frame = frame.apply(pd.to_numeric, errors="coerce").dropna().sort_index()
        return frame[~frame.index.duplicated(keep="last")][OHLCV]

    def _window(
        self, symbol, period_name, period, adjust, start, stop, tz, ttl, today, fresh=False
    ):
        """Fetch one date window; finished windows are cached for good.

        With fresh=True the window that includes today is fetched again even
        when its short TTL has not expired; finished windows stay cached.
        """
        key = (symbol, period_name, start, stop)
        now = time.monotonic()
        hit = self._cache.get(key)
        if hit is not None and (stop < today or (not fresh and now - hit[0] < ttl)):
            return hit[1]
        rows = self._request(
            lambda: self._context_or_create().history_candlesticks_by_date(
                symbol, period, adjust, start, stop
            )
        )
        frame = self._bars(rows, tz)
        self._cache[key] = (now, frame)
        return frame

    def _history(
        self, symbol, period_name, start, end, chunk_days, tz, ttl, fresh=False, progress=None
    ):
        """Every bar between two dates, in end-aligned windows that stay cached.

        Windows line up from the latest date backwards, so widening a range
        (say 59 days to a year) only fetches the newly reached older weeks.
        """
        from longbridge.openapi import AdjustType, Period

        if period_name == "2m":
            period, adjust = Period.Min_2, AdjustType.NoAdjust
        else:
            period, adjust = Period.Day, AdjustType.ForwardAdjust
        frames, cursor, loaded = [], end, 0
        while cursor >= start:
            window_start = cursor - timedelta(days=chunk_days - 1)
            frame = self._window(
                symbol, period_name, period, adjust, window_start, cursor, tz, ttl, end,
                fresh=fresh,
            )
            frames.append(frame)
            loaded += len(frame)
            if progress:
                progress(loaded, len(frames))
            cursor = window_start - timedelta(days=1)
        frames = [frame for frame in frames if not frame.empty]
        if not frames:
            return pd.DataFrame(columns=OHLCV, index=pd.DatetimeIndex([]))
        frame = pd.concat(frames).sort_index()
        frame = frame[~frame.index.duplicated(keep="last")]
        return frame[frame.index >= pd.Timestamp(start)][OHLCV]

    def prices(self, ticker, days=365, fresh=False, progress=None):
        symbol = longbridge_symbol(ticker)
        tz = market_timezone(ticker)
        end = datetime.now(ZoneInfo(tz)).date()
        start = end - timedelta(days=days)

        def build():
            frame = self._history(
                symbol, "1d", start, end, self.daily_chunk_days, tz, self.daily_ttl,
                fresh=fresh, progress=progress,
            )
            frame.index = frame.index.normalize()
            frame = frame[~frame.index.duplicated(keep="last")]
            if frame.empty:
                raise ValueError("no price data")
            return frame

        return self._cached((symbol, "1d", start, end), self.daily_ttl, build, fresh=fresh)

    def intraday(self, ticker, days=7, fresh=False, progress=None):
        symbol = longbridge_symbol(ticker)
        tz = market_timezone(ticker)
        end = datetime.now(ZoneInfo(tz)).date()
        start = end - timedelta(days=days)

        def build():
            frame = self._history(
                symbol, "2m", start, end, self.intraday_chunk_days, tz, self.intraday_ttl,
                fresh=fresh, progress=progress,
            )
            frame = regular_session(frame, tz)
            if frame.empty:
                raise ValueError("no intraday data")
            return frame

        return self._cached(
            (symbol, "2m", start, end), self.intraday_ttl, build, fresh=fresh
        )

    def chain(self, ticker, spot, max_days):
        raise ValueError("options chain is not available from Longbridge")


class DemoProvider:
    """Synthetic data, repeatable per ticker. For trying the dashboard offline."""

    name = "Demo (synthetic)"

    def _rng(self, ticker, salt):
        return np.random.default_rng(zlib.crc32(f"{ticker}:{salt}".encode()))

    def prices(self, ticker, days=365, fresh=False, progress=None):
        rng = self._rng(ticker, "prices")
        bars = round(days * 252 / 365)
        level = rng.uniform(20, 300)
        swing = rng.uniform(0.06, 0.16)
        cycle = rng.uniform(18, 40)
        steps = np.arange(bars)
        drift = np.cumsum(rng.normal(0.0002, 0.004, bars))
        wave = swing * np.sin(2 * np.pi * steps / cycle + rng.uniform(0, 6))
        close = level * np.exp(drift + wave)
        open_ = np.concatenate((close[:1], close[:-1]))
        spread = close * rng.uniform(0.004, 0.02, bars)
        return pd.DataFrame(
            {
                "Open": open_,
                "High": np.maximum(open_, close) + spread / 2,
                "Low": np.minimum(open_, close) - spread / 2,
                "Close": close,
                "Volume": rng.integers(1_000_000, 9_000_000, bars),
            },
            index=pd.bdate_range(end=pd.Timestamp(date.today()), periods=bars),
        )

    def intraday(self, ticker, days=7, fresh=False, progress=None):
        rng = self._rng(ticker, "intraday")
        end = pd.Timestamp(date.today())
        sessions = pd.bdate_range(end=end, periods=2 if days <= 7 else days * 5 // 7)
        level = rng.uniform(20, 300)
        frames = []
        for number, day in enumerate(sessions):
            bars = 195 if number < len(sessions) - 1 else int(rng.integers(30, 196))
            noise = rng.uniform(0.0003, 0.0012) if number else 0.0012
            if number:
                level *= 1 + rng.uniform(-0.015, 0.015)
            close = level * np.exp(np.cumsum(rng.normal(0, noise, bars)))
            open_ = np.concatenate(([level], close[:-1]))
            wick = close * rng.uniform(0.0001, 0.0006, bars)
            frames.append(
                pd.DataFrame(
                    {
                        "Open": open_,
                        "High": np.maximum(open_, close) + wick,
                        "Low": np.minimum(open_, close) - wick,
                        "Close": close,
                        "Volume": rng.integers(10_000, 200_000, bars),
                    },
                    index=pd.date_range(day + pd.Timedelta("09:30:00"), periods=bars, freq="2min"),
                )
            )
            level = close[-1]
        return pd.concat(frames)

    def chain(self, ticker, spot, max_days):
        rng = self._rng(ticker, "chain")
        step = max(round(spot * 0.025), 1)
        strikes = (round(spot / step) + np.arange(-10, 11)) * step
        strikes = strikes[strikes > 0].astype(float)
        call_bias = rng.uniform(0.5, 2.5)
        frames = []
        for days in (14, 42):
            if days > max_days:
                continue
            for is_call in (True, False):
                oi = rng.integers(100, 6000, len(strikes)) * (call_bias if is_call else 1.0)
                frames.append(
                    pd.DataFrame(
                        {
                            "strike": strikes,
                            "t": days / 365.0,
                            "iv": rng.uniform(0.25, 0.6),
                            "oi": oi,
                            "is_call": is_call,
                        }
                    )
                )
        return clean_chain(frames, spot)


PROVIDERS = {
    provider.name: provider
    for provider in (
        YahooProvider(),
        MassiveProvider(),
        TradierProvider(),
        LongbridgeProvider(),
        DemoProvider(),
    )
}
