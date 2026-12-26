"""Web dashboard for the swing-signal screener.

Run with:  streamlit run dashboard.py
"""

import re

import altair as alt
import pandas as pd
import streamlit as st

from screener import options
from screener.backtest import backtest_day, backtest_swing, summarize_trades
from screener.data import PROVIDERS
from screener.daytrade import DaySettings, evaluate_day, split_sessions
from screener.signals import RULES, Settings, evaluate
from screener.tradingview import chart_html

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


def tradingview_chart(ticker, interval):
    st.markdown("**TradingView chart**")
    st.iframe(chart_html(ticker, interval, 560), height=560)
    st.caption(
        "Loaded from TradingView with its own data, so prices can differ from the scan. "
        "It does not show the signal levels."
    )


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


@st.cache_data(ttl=60, show_spinner=False)
def load_intraday(source, ticker):
    return PROVIDERS[source].intraday(ticker)


def intraday_chart(today, row):
    data = today.reset_index()
    data.columns = ["time"] + list(data.columns[1:])
    line = (
        alt.Chart(data)
        .mark_line(color="#4c78a8")
        .encode(
            x=alt.X("time:T", title=None),
            y=alt.Y("Close:Q", title="Price", scale=alt.Scale(zero=False)),
            tooltip=["time:T", "Close:Q"],
        )
    )
    rules = level_rules(
        {
            "Yesterday high": row["prev_high"],
            "Yesterday low": row["prev_low"],
            "Yesterday close": row["prev_close"],
        },
        "y",
    )
    return alt.layer(line, rules).resolve_scale(color="independent").properties(height=380)


def day_section(source, tickers, settings):
    st.title("Day-trade signals")
    st.caption(
        f"Source: {source}. 2-minute candles, regular session only. "
        "Signals are rule checks on delayed data, not trade recommendations."
    )

    results, sessions, problems = {}, {}, []
    progress = st.progress(0.0, text="Loading data")
    for position, ticker in enumerate(tickers, start=1):
        try:
            previous, today = split_sessions(load_intraday(source, ticker))
            results[ticker] = evaluate_day(previous, today, settings)
            sessions[ticker] = today
        except Exception as error:
            problems.append(f"{ticker}: {error}")
        progress.progress(position / len(tickers), text=f"Loaded {ticker}")
    progress.empty()

    if problems:
        with st.expander(f"{len(problems)} data problem(s)"):
            st.write("\n".join(f"- {problem}" for problem in problems))
    if not results:
        st.error("No ticker could be loaded.")
        return

    session_day = max(today.index[-1] for today in sessions.values())
    st.caption(f"Latest candle: {session_day:%Y-%m-%d %H:%M} New York time.")

    table = pd.DataFrame(
        [
            {
                "Ticker": ticker,
                "Signal": row["signal"],
                "Direction": row["direction"] or "flat",
                "Target 2.618": row["target"],
                "Last": row["last"],
                "To target (%)": row["to_target_pct"],
                "Open": row["open"],
                "Yesterday close": row["prev_close"],
                "Gap (%)": row["gap_pct"],
                "Yesterday high": row["prev_high"],
                "Yesterday low": row["prev_low"],
                "Target hit at open": row["reached_at_open"],
                "Candles": row["candles"],
                "Range since open (%)": row["band_pct"],
                "Breakout ready": row["breakout_ready"],
            }
            for ticker, row in results.items()
        ]
    )

    left, right = st.columns(2)
    only_signal = left.checkbox("Only stocks with a signal")
    only_ready = right.checkbox("Only stocks ready to break out")
    shown = table
    if only_signal:
        shown = shown[shown["Signal"]]
    if only_ready:
        shown = shown[shown["Breakout ready"]]
    shown = shown.sort_values(["Breakout ready", "Signal", "Ticker"], ascending=[False, False, True])

    ready = shown[shown["Breakout ready"] & shown["Signal"]]["Ticker"].tolist()
    if ready:
        st.warning("Ready for breakout: " + ", ".join(ready))

    st.subheader(f"{len(shown)} of {len(table)} stocks match")
    st.dataframe(
        shown,
        hide_index=True,
        width="stretch",
        column_config={
            name: st.column_config.NumberColumn(format="%.2f")
            for name in (
                "Target 2.618", "Last", "To target (%)", "Open", "Yesterday close", "Gap (%)",
                "Yesterday high", "Yesterday low", "Range since open (%)",
            )
        },
    )
    if shown.empty:
        return

    st.divider()
    selected = st.selectbox("Stock detail", shown["Ticker"].tolist())
    row = results[selected]
    first, second, third, fourth = st.columns(4)
    first.metric("Direction", row["direction"] or "flat")
    second.metric("Target 2.618", "n/a" if row["target"] is None else f"{row['target']:.2f}")
    third.metric("Gap from yesterday's close", f"{row['gap_pct']:+.2f}%")
    fourth.metric("Range since open", f"{row['band_pct']:.2f}%", f"{row['candles']} candles", delta_color="off")
    st.altair_chart(intraday_chart(sessions[selected], row), width="stretch")
    tradingview_chart(selected, "1")


@st.cache_data(ttl=3600, show_spinner=False)
def run_backtest(source, ticker, setup, settings, days, cost_pct):
    """Return (trades, first bar, last bar) for one ticker."""
    provider = PROVIDERS[source]
    if setup == "Day trade":
        bars = provider.intraday(ticker, days)
        return backtest_day(ticker, bars, settings, cost_pct), bars.index[0], bars.index[-1]
    prices = provider.prices(ticker, days)
    if len(prices) <= settings.lookback + 1:
        raise ValueError("not enough price history for this lookback")
    trades = backtest_swing(ticker, prices, settings, cost_pct)
    return trades, prices.index[settings.lookback], prices.index[-1]


def backtest_section(source, tickers, setup, settings, days, cost_pct):
    st.title(f"Backtest: {setup.lower()}")
    if setup == "Day trade":
        st.caption(
            f"Source: {source}. Entry: next 2-minute open after a close outside the narrow range, "
            "in the target direction. Stop: other side of the range. Target: Fib 2.618. "
            "Open trades close at the end of the day."
        )
    else:
        st.caption(
            f"Source: {source}. Entry: next open after the first close above resistance, when the "
            "attempts and washes rules pass. Stop: last swing low. Target: Fib 1.618. "
            "The delta and gamma rules are not tested: there is no past open interest."
        )

    trades, periods, problems = [], [], []
    progress = st.progress(0.0, text="Running backtest")
    for position, ticker in enumerate(tickers, start=1):
        try:
            found, first, last = run_backtest(source, ticker, setup, settings, days, cost_pct)
            trades.extend(found)
            periods.append((first, last))
        except Exception as error:
            problems.append(f"{ticker}: {error}")
        progress.progress(position / len(tickers), text=f"Tested {ticker}")
    progress.empty()

    if problems:
        with st.expander(f"{len(problems)} data problem(s)"):
            st.write("\n".join(f"- {problem}" for problem in problems))
    if not periods:
        st.error("No ticker could be tested.")
        return

    first = min(period[0] for period in periods)
    last = max(period[1] for period in periods)
    st.caption(f"Tested {len(periods)} stock(s), {first:%Y-%m-%d} to {last:%Y-%m-%d}.")
    table, stats = summarize_trades(trades)
    if table.empty:
        st.info("The setup produced no trades. Try more history, more tickers or looser rules.")
        return

    def show(value, pattern):
        return "n/a" if value is None else pattern.format(value)

    top, bottom = st.columns(4), st.columns(4)
    top[0].metric("Closed trades", stats["trades"])
    top[1].metric("Win rate", show(stats["win_rate"], "{:.0f}%"))
    top[2].metric("Average return", show(stats["average"], "{:+.2f}%"))
    top[3].metric("Average R", show(stats["average_r"], "{:+.2f}"))
    bottom[0].metric("Sum of returns", show(stats["total"], "{:+.2f}%"))
    bottom[1].metric("Profit factor", show(stats["profit_factor"], "{:.2f}"))
    bottom[2].metric("Largest drawdown", show(stats["drawdown"], "{:.2f} pts"))
    bottom[3].metric("Still open", stats["open"])
    if stats["trades"] < 30:
        st.warning("Fewer than 30 closed trades: too few to judge whether the setup works.")

    closed = table[table["reason"] != "open"].sort_values("exit_time")
    if not closed.empty:
        curve = pd.DataFrame(
            {"time": closed["exit_time"], "total": closed["return_pct"].astype(float).cumsum()}
        )
        st.altair_chart(
            alt.Chart(curve)
            .mark_line(point=True, color="#4c78a8")
            .encode(
                x=alt.X("time:T", title=None),
                y=alt.Y("total:Q", title="Sum of returns (%)"),
                tooltip=["time:T", alt.Tooltip("total:Q", format="+.2f")],
            )
            .properties(height=280),
            width="stretch",
        )

    names = {
        "ticker": "Ticker", "side": "Side", "entry_time": "Entry time", "entry": "Entry",
        "stop": "Stop", "target": "Target", "exit_time": "Exit time", "exit": "Exit",
        "reason": "Exit reason", "return_pct": "Return (%)", "r_multiple": "R",
    }
    shown = table.sort_values("entry_time", ascending=False).rename(columns=names)
    st.dataframe(
        shown,
        hide_index=True,
        width="stretch",
        column_config={
            name: st.column_config.NumberColumn(format="%.2f")
            for name in ("Entry", "Stop", "Target", "Exit", "Return (%)", "R")
        },
    )
    st.download_button("Download trades (CSV)", shown.to_csv(index=False), "backtest.csv", "text/csv")
    st.caption("Past results do not predict future ones. Returns use equal-sized trades, not compounded.")
    tradingview_chart(
        st.selectbox("Chart", sorted(table["ticker"].unique())), "1" if setup == "Day trade" else "D"
    )


with st.sidebar:
    st.header("Scan")
    mode = st.radio("Section", ["Swing trade", "Day trade", "Backtest"])
    backtesting = mode == "Backtest"
    setup = st.radio("Setup to test", ["Swing trade", "Day trade"]) if backtesting else mode
    with st.form("scan"):
        source = st.selectbox("Data source", list(PROVIDERS), key="source")
        ticker_text = st.text_area("Tickers", DEFAULT_TICKERS, height=100, key="tickers")
        if setup == "Swing trade":
            if not backtesting:
                max_days = st.slider("Option expiries within (days)", 7, 120, 45)
            st.subheader("Chart rules")
            lookback = st.slider("Lookback (trading days)", 40, 250, 120)
            reversal_pct = st.slider("Swing size (%)", 2.0, 15.0, 5.0, 0.5)
            tolerance_pct = st.slider("Level tolerance (%)", 0.5, 5.0, 2.0, 0.5)
            tests = st.slider("Break-through attempts", 1, 8, (3, 5))
            washes = st.slider("Bottom washes", 1, 8, (3, 4))
            option_rules = {}
            if not backtesting:
                st.subheader("Options rules")
                option_rules["dex_ratio_min"] = st.slider("Minimum delta ratio", 0.0, 1.0, 0.3, 0.05)
                option_rules["flip_warn_pct"] = st.slider(
                    "Gamma-zero warning distance (%)", 0.5, 10.0, 3.0, 0.5
                )
        else:
            st.subheader("Day-trade rules")
            max_gap_pct = st.slider("Maximum open gap from yesterday's close (%)", 0.1, 5.0, 1.0, 0.1)
            min_candles = st.slider("Candles before breakout alert (2-minute)", 10, 120, 40)
            max_band_pct = st.slider("Maximum range since the open (%)", 0.2, 5.0, 1.5, 0.1)
        if backtesting:
            st.subheader("Backtest")
            if setup == "Day trade":
                history_days = st.slider("History (calendar days)", 10, 365, 59)
                st.caption("Yahoo has at most 59 days of 2-minute candles, Tradier about 19.")
            else:
                history_days = 365 * st.slider("History (years)", 1, 10, 5)
            cost_pct = st.number_input("Cost per round trip (%)", 0.0, 2.0, 0.05, 0.01)
        st.form_submit_button("Run backtest" if backtesting else "Scan", type="primary")

tickers = parse_tickers(ticker_text)
if not tickers:
    st.info("Enter at least one ticker in the sidebar.")
    st.stop()

if setup == "Day trade":
    day_settings = DaySettings(max_gap_pct, min_candles, max_band_pct)
    if backtesting:
        backtest_section(source, tickers, setup, day_settings, history_days, cost_pct)
    else:
        day_section(source, tickers, day_settings)
    st.stop()

settings = Settings(
    lookback=lookback,
    reversal_pct=reversal_pct,
    tolerance_pct=tolerance_pct,
    tests_min=tests[0],
    tests_max=tests[1],
    washes_min=washes[0],
    washes_max=washes[1],
    **option_rules,
)

if backtesting:
    backtest_section(source, tickers, setup, settings, history_days, cost_pct)
    st.stop()

st.title("Swing signal screener")
st.caption(
    f"Source: {source}. Signals are rule checks on delayed data, not trade recommendations."
)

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
tradingview_chart(selected, "D")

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
