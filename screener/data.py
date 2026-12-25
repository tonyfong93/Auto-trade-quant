"""Price and options-chain sources for the screener."""

import zlib
from datetime import date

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


PROVIDERS = {provider.name: provider for provider in (YahooProvider(), DemoProvider())}
