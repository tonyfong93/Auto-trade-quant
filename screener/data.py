"""Price and options-chain sources for the screener."""

import json
import os
import urllib.error
import urllib.parse
import urllib.request
import zlib
from datetime import date, timedelta

import numpy as np
import pandas as pd

CHAIN_COLUMNS = ["strike", "t", "iv", "oi", "is_call"]
MIN_IV = 0.01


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

    def prices(self, ticker):
        import yfinance as yf

        frame = yf.Ticker(ticker).history(period="1y", interval="1d", auto_adjust=True)
        if frame.empty:
            raise ValueError("no price data")
        return frame[["Open", "High", "Low", "Close", "Volume"]].dropna()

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

    def prices(self, ticker):
        today = date.today()
        payload = self._fetch(
            "/markets/history",
            {
                "symbol": ticker,
                "interval": "daily",
                "start": (today - timedelta(days=365)).isoformat(),
                "end": today.isoformat(),
            },
        )
        days = _as_list((payload.get("history") or {}).get("day"))
        if not days:
            raise ValueError("no price data")
        frame = pd.DataFrame(days)
        frame.index = pd.to_datetime(frame["date"])
        frame = frame.rename(
            columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"}
        )[["Open", "High", "Low", "Close", "Volume"]]
        return frame.apply(pd.to_numeric, errors="coerce").dropna().sort_index()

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


class DemoProvider:
    """Synthetic data, repeatable per ticker. For trying the dashboard offline."""

    name = "Demo (synthetic)"

    def _rng(self, ticker, salt):
        return np.random.default_rng(zlib.crc32(f"{ticker}:{salt}".encode()))

    def prices(self, ticker):
        rng = self._rng(ticker, "prices")
        bars = 252
        level = rng.uniform(20, 300)
        swing = rng.uniform(0.06, 0.16)
        cycle = rng.uniform(18, 40)
        steps = np.arange(bars)
        drift = np.cumsum(rng.normal(0.0002, 0.004, bars))
        wave = swing * np.sin(2 * np.pi * steps / cycle + rng.uniform(0, 6))
        close = level * np.exp(drift + wave)
        spread = close * rng.uniform(0.004, 0.02, bars)
        return pd.DataFrame(
            {
                "Open": close,
                "High": close + spread,
                "Low": close - spread,
                "Close": close,
                "Volume": rng.integers(1_000_000, 9_000_000, bars),
            },
            index=pd.bdate_range(end=pd.Timestamp(date.today()), periods=bars),
        )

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


PROVIDERS = {provider.name: provider for provider in (YahooProvider(), TradierProvider(), DemoProvider())}
