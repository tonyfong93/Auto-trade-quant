"""Equal-weight US stock breadth from aligned daily adjusted closes."""

import io
import urllib.request

import pandas as pd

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


def scan_breadth(symbols, progress):
    import yfinance as yf

    # Keep only each stock's actual history until we know the shared session calendar.
    # Padding thousands of recent listings back to the 1960s at once is expensive.
    prices = {}
    calendar = pd.DatetimeIndex([], name="Date")
    for start in range(0, len(symbols), BATCH_SIZE):
        batch = symbols[start:start + BATCH_SIZE]
        data = yf.download(batch, period="max", auto_adjust=True, threads=5, progress=False)
        if not data.empty:
            calendar = calendar.union(data.index)
            for symbol, series in data["Close"].items():
                prices[symbol] = series.dropna().copy()
        progress(start + len(batch), len(symbols))
    if calendar.empty:
        raise ValueError("Yahoo Finance returned no daily prices. Try again later.")
    calendar = calendar.sort_values()
    batches = (
        pd.DataFrame({s: prices.pop(s, None) for s in symbols[i:i + BATCH_SIZE]}, index=calendar, dtype=float)
        for i in range(0, len(symbols), BATCH_SIZE)
    )
    return _aggregate(batches, len(symbols))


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
    return _aggregate([closes], len(closes.columns))


def _batch_counts(closes):
    # Never fill gaps: both consecutive sessions must have a quote for a vote.
    change = closes.diff()
    history = pd.DataFrame({
        "Advancing": (change > 0).sum(axis=1),
        "Declining": (change < 0).sum(axis=1),
        "Unchanged": (change == 0).sum(axis=1),
    }).iloc[1:].copy()
    if history.empty:
        raise ValueError("No stocks have prices for both of the latest two sessions.")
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


def _aggregate(batches, universe_size):
    """Combine counts before applying coverage, so small batches get no extra weight."""
    history = None
    details = []
    for closes in batches:
        counts, detail = _batch_counts(closes)
        history = counts if history is None else history + counts
        if not detail.empty:
            details.append(detail)
    if not details:
        raise ValueError("No stocks have prices for both of the latest two sessions.")
    history["Net advances"] = history["Advancing"] - history["Declining"]
    history["A/D line"] = history["Net advances"].cumsum()
    eligible = history["Eligible stocks"]
    history["Market health (%)"] = 100 * history.pop("Above") / eligible.where(eligible >= MIN_HEALTH_COVERAGE * universe_size)
    return history, pd.concat(details).sort_values("Change (%)", ascending=False)
