"""Equal-weight US stock breadth from aligned daily adjusted closes."""

import io
import math
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from numbers import Real

import pandas as pd

from screener.data import MARKET_TZ, regular_session

MIN_HEALTH_COVERAGE = 0.8
BATCH_SIZE = 50
INDEX_SOURCES = {
    "S&P 500": ("https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv", "Symbol"),
    "Nasdaq-100": ("https://raw.githubusercontent.com/Gary-Strauss/NASDAQ100_Constituents/master/data/nasdaq100_constituents.csv", "Ticker"),
}
NASDAQ_LISTED = "Nasdaq-listed stocks"
UNIVERSES = [*INDEX_SOURCES, NASDAQ_LISTED, "Custom US stocks"]


def nasdaq_equities(directory):
    """Select equity listings by security type, not by the issuer's name or ticker suffix."""
    kind = directory["Security Name"].str.split(" - ", n=1).str[-1]
    stock = kind.str.contains(
        r"\b(?:common|ordinary|ord|capital stock|voting shares?|registered shares?|registry shares?|"
        r"american deposit[ao]ry|adss?|adrs?|class [a-z] shares?|shares of beneficial interest|"
        r"real estate investment trust|business development company)\b", case=False, na=False,
    )
    other = kind.str.contains(
        r"\b(?:warrants?|rights?|units?|preferred|preference|notes?|debentures?|fund)\b",
        case=False, na=False,
    )
    listed = (directory["Test Issue"] == "N") & (directory["ETF"] == "N") & (directory["NextShares"] == "N")
    return directory.loc[listed & stock & ~other, "Symbol"]


def universe_symbols(universe):
    if universe == NASDAQ_LISTED:
        url = "https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt"
        with urllib.request.urlopen(url, timeout=15) as response:
            directory = pd.read_csv(io.BytesIO(response.read()), sep="|", encoding="latin1", keep_default_na=False)
            symbols = nasdaq_equities(directory)
    else:
        url, column = INDEX_SOURCES[universe]
        with urllib.request.urlopen(url, timeout=15) as response:
            symbols = pd.read_csv(io.BytesIO(response.read()), keep_default_na=False)[column]
    symbols = symbols.str.strip().str.upper().str.replace(".", "-", regex=False)
    symbols = symbols[symbols.str.fullmatch(r"[A-Z]{1,6}(-[A-Z])?")].unique().tolist()
    if not symbols:
        raise ValueError(f"No stock symbols returned for {universe}.")
    return symbols


def _market_time(value):
    """Yahoo metadata may contain Unix seconds or timezone-aware timestamps."""
    if value is None:
        return None
    try:
        stamp = pd.Timestamp(value, unit="s", tz="UTC") if isinstance(value, Real) else pd.Timestamp(value)
        if stamp.tzinfo is not None:
            return stamp.tz_convert(MARKET_TZ).tz_localize(None)
    except (ValueError, TypeError, OverflowError):
        pass
    return None


def _valid_price(value):
    return isinstance(value, Real) and math.isfinite(value) and value > 0


def _session_price(day, metadata, bars):
    """Prefer the regular quote (including closing prints), then the final regular bar."""
    opening = day + pd.Timedelta(hours=9, minutes=30)
    closing = day + pd.Timedelta(hours=16)
    regular = (metadata.get("currentTradingPeriod") or {}).get("regular") or {}
    end = _market_time(regular.get("end"))
    if end is not None and opening < end <= closing:
        closing = end  # Includes early closes when Yahoo reports this session's hours.
    stamp = _market_time(metadata.get("regularMarketTime"))
    quote = metadata.get("regularMarketPrice")
    # Yahoo sometimes timestamps the closing auction at 16:00:01 ET.
    if stamp is not None and opening <= stamp < closing + pd.Timedelta(minutes=1) and _valid_price(quote):
        return float(quote), "Regular quote"
    if not bars.empty and "Close" in bars:
        closes = regular_session(bars)["Close"].sort_index()
        closes = closes.loc[(closes.index >= opening) & (closes.index < closing)].dropna()
        if not closes.empty and _valid_price(closes.iloc[-1]):
            return float(closes.iloc[-1]), "5-minute bar"
    return None


def _fallback_price(symbol, day):
    import yfinance as yf

    try:
        ticker = yf.Ticker(symbol)
    except Exception:
        return None
    try:
        bars = ticker.history(period="5d", interval="5m", prepost=False, auto_adjust=False, timeout=10)
    except Exception:
        bars = pd.DataFrame()
    try:
        metadata = ticker.history_metadata or {}
    except Exception:
        metadata = {}
    try:
        if metadata.get("symbol", symbol) != symbol or metadata.get("currency", "USD") != "USD":
            return None
        return _session_price(day, metadata, bars)
    except (AttributeError, KeyError, TypeError, ValueError):
        # A malformed response for one ticker must not discard the entire scan.
        return None


def _recover_latest(prices, raw_latest, calendar, progress):
    if len(calendar) < 2:
        return {}
    previous, day = calendar[-2:]
    candidates = []
    for symbol, (raw_day, raw_close) in raw_latest.items():
        series = prices[symbol]
        # Never splice raw prices onto a different adjustment basis or across a gap.
        if (raw_day == previous and not series.empty and series.index[-1] == previous
                and _valid_price(raw_close) and math.isclose(raw_close, series.iloc[-1], rel_tol=1e-6)):
            candidates.append(symbol)
    sources = {}
    if candidates:
        progress(0, len(candidates))
        with ThreadPoolExecutor(max_workers=5) as pool:
            replacements = pool.map(lambda s: _fallback_price(s, day), candidates)
            for done, (symbol, replacement) in enumerate(zip(candidates, replacements), 1):
                if replacement is not None:
                    value, sources[symbol] = replacement
                    prices[symbol].loc[day] = value
                if done % BATCH_SIZE == 0 or done == len(candidates):
                    progress(done, len(candidates))
    return sources


def scan_breadth(symbols, progress, fallback_progress=None):
    import yfinance as yf

    # Keep only each stock's actual history until we know the shared session calendar.
    # Padding thousands of recent listings back to the 1960s at once is expensive.
    prices = {}
    raw_latest = {}
    calendar = pd.DatetimeIndex([], name="Date")
    for start in range(0, len(symbols), BATCH_SIZE):
        batch = symbols[start:start + BATCH_SIZE]
        data = yf.download(batch, period="max", auto_adjust=False, actions=True, threads=5, progress=False)
        if not data.empty:
            data.index = data.index.tz_localize(None).normalize()
            calendar = calendar.union(data.index)
            adjusted = data["Adj Close"] if "Adj Close" in data else data["Close"]
            for symbol, series in adjusted.items():
                prices[symbol] = series.dropna().copy()
                if prices[symbol].empty or "Adj Close" not in data:
                    continue
                last = prices[symbol].index[-1]
                if last < data.index[-1] and any(
                    data[field, symbol].loc[last:].iloc[1:].fillna(0).ne(0).any()
                    for field in ("Dividends", "Stock Splits") if (field, symbol) in data
                ):
                    continue
                raw_latest[symbol] = (last, data.at[last, ("Close", symbol)])
        progress(start + len(batch), len(symbols))
    calendar = calendar.sort_values()
    sources = _recover_latest(prices, raw_latest, calendar, fallback_progress or progress)
    latest = max((series.index.max() for series in prices.values() if not series.empty), default=None)
    sessions = _priced_sessions(calendar, latest)
    batches = (
        pd.DataFrame({s: prices.pop(s, None) for s in symbols[i:i + BATCH_SIZE]}, index=sessions, dtype=float)
        for i in range(0, len(symbols), BATCH_SIZE)
    )
    history, detail = _aggregate(batches, len(symbols), sessions, calendar[-1])
    if sources:
        detail["Price source"] = [sources.get(s, "Daily close") for s in detail.index]
    return history, detail


def market_health(detail, universe_size):
    """Classify medium-term participation only with at least 80% coverage."""
    average = detail["SMA 50"]
    eligible = int(average.count())
    above = int((detail["Latest"] > average).sum())
    rating = None
    if eligible and eligible >= MIN_HEALTH_COVERAGE * universe_size:
        share = above / eligible
        if share >= 0.75:
            rating = "Very strong"
        elif share >= 0.60:
            rating = "Strong"
        elif share >= 0.40:
            rating = "Neutral"
        elif share >= 0.25:
            rating = "Weak"
        else:
            rating = "Very weak"
    return rating, above, eligible


def market_breadth(closes):
    sessions = _priced_sessions(closes.index, closes.last_valid_index())
    return _aggregate([closes.loc[sessions]], len(closes.columns), sessions, closes.index[-1])


def _priced_sessions(calendar, latest):
    # Yahoo can append empty rows. Trim only the tail, across the entire universe,
    # so a missing day inside the history still breaks consecutive comparisons.
    if latest is None:
        raise ValueError("Yahoo Finance returned no closing prices. Try again later.")
    sessions = calendar[:calendar.get_loc(latest) + 1]
    if len(sessions) < 2:
        raise ValueError("Yahoo Finance returned only one session with prices. Two are required.")
    return sessions


def _batch_counts(closes):
    # Never fill gaps: both consecutive sessions must have a quote for a vote.
    change = closes.diff()
    history = pd.DataFrame({
        "Advancing": (change > 0).sum(axis=1),
        "Declining": (change < 0).sum(axis=1),
        "Unchanged": (change == 0).sum(axis=1),
    }).iloc[1:].copy()
    detail = pd.DataFrame({
        "Previous close": closes.iloc[-2],
        "Latest": closes.iloc[-1],
        "Change (%)": 100 * change.iloc[-1] / closes.iloc[-2],
    }).dropna()
    average = closes.rolling(50, min_periods=50).mean()
    history["Eligible stocks"] = average.count(axis=1)
    history["Above"] = (closes > average).sum(axis=1)
    for window in (20, 50, 200):
        values = average.iloc[-1] if window == 50 else closes.tail(window).sum(min_count=window) / window
        detail[f"SMA {window}"] = values.reindex(detail.index)
    return history, detail


def _aggregate(batches, universe_size, sessions, last_returned):
    """Combine counts before applying coverage, so small batches get no extra weight."""
    history = None
    details = []
    for closes in batches:
        counts, detail = _batch_counts(closes)
        history = counts if history is None else history + counts
        if not detail.empty:
            details.append(detail)
    if not details:
        raise ValueError(
            f"No stocks have closing prices on both {sessions[-2]} and {sessions[-1]}. "
            "Try again later or check the selected symbols."
        )
    # Streamlit serializes frame metadata as JSON for the charts and table.
    history.attrs["previous_session"] = str(sessions[-2])
    history.attrs["last_returned"] = str(last_returned)
    history["Net advances"] = history["Advancing"] - history["Declining"]
    history["A/D line"] = history["Net advances"].cumsum()
    eligible = history["Eligible stocks"]
    history["Market health (%)"] = 100 * history.pop("Above") / eligible.where(eligible >= MIN_HEALTH_COVERAGE * universe_size)
    return history, pd.concat(details).sort_values("Change (%)", ascending=False)
