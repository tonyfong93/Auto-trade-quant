"""Web dashboard for the swing-signal screener.

Run with:  streamlit run dashboard.py
"""

import re

import altair as alt
import pandas as pd
import streamlit as st

from screener import options
from screener.data import PROVIDERS
from screener.signals import RULES, Settings, evaluate

DEFAULT_TICKERS = "AAPL, MSFT, NVDA, AMD, TSLA, META, AMZN, GOOGL, PLTR, COIN"
TICKER_PATTERN = re.compile(r"^[A-Z0-9.\-]{1,10}$")
MAX_TICKERS = 50

st.set_page_config(page_title="Swing signal screener", layout="wide")


@st.cache_data(ttl=900, show_spinner=False)
def load(source, ticker, max_days):
    provider = PROVIDERS[source]
    prices = provider.prices(ticker)
    spot = float(prices["Close"].iloc[-1])
    try:
        return prices, provider.chain(ticker, spot, max_days), None
    except Exception as error:  # options data is optional; price rules still run
        return prices, None, str(error)


def parse_tickers(text):
    tickers = []
    for item in re.split(r"[,\s]+", text.upper()):
        if TICKER_PATTERN.match(item) and item not in tickers:
            tickers.append(item)
    return tickers[:MAX_TICKERS]


def level_rules(levels, orient):
    """Labelled reference lines; orient is 'y' for prices or 'x' for strikes."""
    data = pd.DataFrame(
        [{"level": name, "value": value} for name, value in levels.items() if value]
    )
    if data.empty:
        return None
    encoding = {orient: alt.Y("value:Q") if orient == "y" else alt.X("value:Q")}
    return (
        alt.Chart(data)
        .mark_rule(strokeDash=[5, 4])
        .encode(color=alt.Color("level:N", title="Level"), tooltip=["level", "value"], **encoding)
    )


def price_chart(prices, row, lookback):
    window = prices.tail(lookback).reset_index()
    window.columns = ["date"] + list(window.columns[1:])
    line = (
        alt.Chart(window)
        .mark_line(color="#8a8f98")
        .encode(
            x=alt.X("date:T", title=None),
            y=alt.Y("Close:Q", title="Price", scale=alt.Scale(zero=False)),
        )
    )
    swings = pd.DataFrame(
        [
            {"date": window["date"].iloc[pivot.index], "price": pivot.price, "kind": pivot.kind}
            for pivot in row["pivots"]
        ]
    )
    layers = [line]
    if not swings.empty:
        base = alt.Chart(swings).encode(x="date:T", y="price:Q")
        layers.append(base.mark_line(color="#4c78a8", strokeWidth=1))
        layers.append(base.mark_point(filled=True, size=50).encode(shape="kind:N", tooltip=["date", "price", "kind"]))
    rules = level_rules(
        {
            "Resistance": row["resistance"],
            "Fib 1.618": row["fib_1618"],
            "Fib 2.618": row["fib_2618"],
            "Call wall": row["call_wall"],
            "Gamma zero": row["gamma_flip"],
        },
        "y",
    )
    if rules is not None:
        layers.append(rules)
    return alt.layer(*layers).resolve_scale(color="independent").properties(height=380)


def strike_chart(table, call_column, put_column, title, spot):
    data = (
        table[[call_column, put_column]]
        .rename(columns={call_column: "Calls", put_column: "Puts"})
        .reset_index()
        .melt("strike", var_name="side", value_name="exposure")
    )
    data["exposure"] /= 1e6
    bars = (
        alt.Chart(data)
        .mark_bar()
        .encode(
            x=alt.X("strike:Q", title="Strike"),
            y=alt.Y("exposure:Q", title=title),
            color=alt.Color("side:N", title=None, scale=alt.Scale(domain=["Calls", "Puts"], range=["#2ca02c", "#d62728"])),
            tooltip=["strike", "side", alt.Tooltip("exposure:Q", format=",.2f")],
        )
    )
    spot_line = alt.Chart(pd.DataFrame({"value": [spot]})).mark_rule(strokeDash=[5, 4]).encode(x="value:Q")
    return (bars + spot_line).properties(height=300)


with st.sidebar:
    st.header("Scan")
    with st.form("scan"):
        source = st.selectbox("Data source", list(PROVIDERS))
        ticker_text = st.text_area("Tickers", DEFAULT_TICKERS, height=100)
        max_days = st.slider("Option expiries within (days)", 7, 120, 45)
        st.subheader("Chart rules")
        lookback = st.slider("Lookback (trading days)", 40, 250, 120)
        reversal_pct = st.slider("Swing size (%)", 2.0, 15.0, 5.0, 0.5)
        tolerance_pct = st.slider("Level tolerance (%)", 0.5, 5.0, 2.0, 0.5)
        tests = st.slider("Break-through attempts", 1, 8, (3, 5))
        washes = st.slider("Bottom washes", 1, 8, (3, 4))
        st.subheader("Options rules")
        dex_ratio_min = st.slider("Minimum delta ratio", 0.0, 1.0, 0.3, 0.05)
        flip_warn_pct = st.slider("Gamma-zero warning distance (%)", 0.5, 10.0, 3.0, 0.5)
        st.form_submit_button("Scan", type="primary")

settings = Settings(
    lookback=lookback,
    reversal_pct=reversal_pct,
    tolerance_pct=tolerance_pct,
    tests_min=tests[0],
    tests_max=tests[1],
    washes_min=washes[0],
    washes_max=washes[1],
    dex_ratio_min=dex_ratio_min,
    flip_warn_pct=flip_warn_pct,
)

st.title("Swing signal screener")
st.caption(
    f"Source: {source}. Signals are rule checks on delayed data, not trade recommendations."
)

tickers = parse_tickers(ticker_text)
if not tickers:
    st.info("Enter at least one ticker in the sidebar.")
    st.stop()

results, loaded, problems = {}, {}, []
progress = st.progress(0.0, text="Loading data")
for position, ticker in enumerate(tickers, start=1):
    try:
        prices, chain, chain_error = load(source, ticker, max_days)
        results[ticker] = evaluate(prices, chain, settings)
        loaded[ticker] = (prices, chain)
        if chain_error:
            problems.append(f"{ticker}: no options data ({chain_error})")
        elif chain is None or chain.empty:
            problems.append(f"{ticker}: no usable options data")
    except Exception as error:
        problems.append(f"{ticker}: {error}")
    progress.progress(position / len(tickers), text=f"Loaded {ticker}")
progress.empty()

if problems:
    with st.expander(f"{len(problems)} data problem(s)"):
        st.write("\n".join(f"- {problem}" for problem in problems))
if not results:
    st.error("No ticker could be loaded.")
    st.stop()

table = pd.DataFrame(
    [
        {
            "Ticker": ticker,
            "Score": row["score"],
            "Close": row["close"],
            "Resistance": row["resistance"],
            "Attempts": row["resistance_tests"],
            "Broke out": row["breakout"],
            "Fib 1.618": row["fib_1618"],
            "Fib 2.618": row["fib_2618"],
            "Washes": row["washes"],
            "Call wall": row["call_wall"],
            "Wall attempts": row["wall_tests"],
            "Net delta ($M)": None if row["net_dex"] is None else row["net_dex"] / 1e6,
            "Delta ratio": row["dex_ratio"],
            "Net gamma ($M per 1%)": None if row["net_gex"] is None else row["net_gex"] / 1e6,
            "Gamma zero": row["gamma_flip"],
            "Distance to gamma zero (%)": row["flip_distance_pct"],
            "Squeeze risk": row["squeeze_risk"],
            "1 Attempts": row["rule_breakout_tests"],
            "3 Wall attempts": row["rule_wall_tests"],
            "4 Delta": row["rule_delta"],
            "7 Washes": row["rule_washes"],
        }
        for ticker, row in results.items()
    ]
)

left, middle, right = st.columns(3)
min_score = left.slider("Minimum rules passed", 0, len(RULES), 0)
only_breakout = middle.checkbox("Only stocks that broke out")
hide_squeeze = right.checkbox("Hide gamma squeeze risk")

shown = table[table["Score"] >= min_score]
if only_breakout:
    shown = shown[shown["Broke out"]]
if hide_squeeze:
    shown = shown[shown["Squeeze risk"] != True]  # noqa: E712 - keeps rows without options data
shown = shown.sort_values(["Score", "Ticker"], ascending=[False, True])

st.subheader(f"{len(shown)} of {len(table)} stocks match")
st.dataframe(
    shown,
    hide_index=True,
    width="stretch",
    column_config={
        "Score": st.column_config.ProgressColumn("Rules passed", min_value=0, max_value=len(RULES), format="%d"),
        **{
            name: st.column_config.NumberColumn(format="%.2f")
            for name in (
                "Close", "Resistance", "Fib 1.618", "Fib 2.618", "Call wall", "Net delta ($M)",
                "Delta ratio", "Net gamma ($M per 1%)", "Gamma zero", "Distance to gamma zero (%)",
            )
        },
    },
)

if shown.empty:
    st.stop()

st.divider()
selected = st.selectbox("Stock detail", shown["Ticker"].tolist())
row = results[selected]
prices, chain = loaded[selected]

st.altair_chart(price_chart(prices, row, settings.lookback), width="stretch")

if chain is None or chain.empty:
    st.info("No options data for this stock, so the exposure charts are unavailable.")
else:
    by_strike = options.exposure_by_strike(chain, row["close"])
    delta_column, gamma_column = st.columns(2)
    with delta_column:
        st.markdown("**Delta exposure by strike**")
        st.altair_chart(
            strike_chart(by_strike, "call_dex", "put_dex", "Delta exposure ($M)", row["close"]),
            width="stretch",
        )
    with gamma_column:
        st.markdown("**Gamma exposure by strike**")
        st.altair_chart(
            strike_chart(by_strike, "call_gex", "put_gex", "Gamma exposure ($M per 1%)", row["close"]),
            width="stretch",
        )
    st.caption("The dashed line marks the last close.")
