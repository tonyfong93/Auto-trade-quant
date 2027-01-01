"""Web dashboard for the swing, day-trade and backtest pages.

Run with:  streamlit run dashboard.py
"""

import os
import re
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import altair as alt
import pandas as pd
import streamlit as st

from screener import breadth, options
from screener.alerts import latest_by_ticker, load_signals
from screener.backtest import (
    DEFAULT_CAPITAL,
    backtest_day,
    backtest_swing,
    exit_after_fill,
    finished_sessions,
    summarize_trades,
)
from screener.data import HK_TZ, MARKET_TZ, PROVIDERS, market_timezone
from screener.daytrade import DaySettings, evaluate_day, since_open_pct, split_sessions
from screener.health_fib import draw_health_chart
from screener.rangetrade import (
    MIN_TARGET_PROFIT_PCT,
    entry_price,
    find_range_trade,
    meets_target_minimum,
    predicted_profit_pct,
    predicted_stop_loss_pct,
    target_profit_pct,
)
from screener.signals import RULES, Settings, evaluate
from screener.style import BRAND, CSS, health_panel
from screener.tradingview import chart_html

DEFAULT_TICKERS = "AAPL, MSFT, NVDA, AMD, TSLA, META, AMZN, GOOGL, PLTR, COIN"
DEFAULT_HK_TICKERS = "100, 700, 9988, 3690, 1211, 1299, 5, 1810"
TICKER_PATTERN = re.compile(r"^[A-Z0-9.:\-]{1,10}$")
MAX_TICKERS = 50
AUTO_REFRESH_SECONDS = 10
BREADTH_TTL = 60 * 60

UP, DOWN, ACCENT, MUTED = "#37e8ac", "#ff698b", "#42e2ff", "#98aec5"
UP_FILLS = ("#12403b", "#0f5f57", "#0b7d70")
DOWN_FILLS = ("#4a2226", "#852a30", "#c62f36")
LEVEL_COLORS = {
    "Resistance": "#f0b429",
    "Fib 1.618": "#58a6ff",
    "Fib 2.618": "#bc8cff",
    "Call wall": "#ff9f5a",
    "Gamma zero": "#f778ba",
    "Target 2.618": "#bc8cff",
    "Yesterday high": "#f0b429",
    "Yesterday low": "#ff9f5a",
    "Yesterday close": "#8b949e",
    "Entry 0.786": ACCENT,
    "Target 1.618": UP,
    "Stop 0.2": DOWN,
    "Day high": "#f0b429",
    "Day low": "#ff9f5a",
}

PINNED = st.column_config.TextColumn(pinned=True)
SINCE_OPEN = st.column_config.NumberColumn(
    format="%+.2f%%",
    help="Price change from the latest session's open to its last price, or its close once the market has shut.",
)

st.set_page_config(
    page_title="AutoTrade Quant", page_icon=":material/candlestick_chart:", layout="wide"
)
st.html(CSS)


def page_heading(category, title, description):
    with st.container(key="hero", gap=None):
        st.html(f'<div class="eyebrow">{category}</div>')
        st.title(title, anchor=False)
        st.caption(description)


def metric_row(key, items):
    """Bordered cards from (label, value) pairs; the CSS wraps them to fit."""
    with st.container(key=f"cards_{key}"):
        for label, value in items:
            st.metric(label, value, border=True)


def price_text(value):
    return "n/a" if value is None else f"{value:,.2f}"


def show_problems(problems):
    if problems:
        with st.expander(f"{len(problems)} data problem(s)", icon=":material/error:"):
            st.write("\n".join(f"- {problem}" for problem in problems))


def rule_badge(rule, row, chain):
    name = {
        "rule_breakout_tests": "Attempts",
        "rule_wall_tests": "Wall attempts",
        "rule_delta": "Delta",
        "rule_washes": "Washes",
    }[rule]
    if rule in ("rule_wall_tests", "rule_delta") and (chain is None or chain.empty):
        return f":gray-badge[{name}: no data]"
    return f":green-badge[{name}: pass]" if row[rule] else f":red-badge[{name}: fail]"


def color_sign(value):
    if pd.isna(value) or value == 0:
        return ""
    return f"color: {UP if value > 0 else DOWN}"


def fill_move(value):
    """Fill a cell green or red, stronger from 1% and again from 3%."""
    if pd.isna(value) or round(value, 2) == 0:
        return ""
    shades = UP_FILLS if value > 0 else DOWN_FILLS
    shade = shades[(abs(value) >= 1) + (abs(value) >= 3)]
    return f"background-color: {shade}; color: #ffffff; font-weight: 600"


@st.cache_data(ttl=30, show_spinner=False)
def load_prices(source, ticker, refresh_slot):
    """Latest daily prices for one ticker, refreshed once per 10-second slot."""
    return PROVIDERS[source].prices(ticker, fresh=True)


@st.cache_data(ttl=900, show_spinner=False)
def load_chain(source, ticker, max_days, _spot):
    """Options chain, kept for 15 minutes so auto-refresh does not hammer it."""
    return PROVIDERS[source].chain(ticker, _spot, max_days)


def load(source, ticker, max_days, refresh_slot=None):
    prices = load_prices(source, ticker, refresh_slot)
    spot = float(prices["Close"].iloc[-1])
    try:
        return prices, load_chain(source, ticker, max_days, spot), None
    except Exception as error:  # options data is optional; price rules still run
        return prices, None, str(error)


def tradingview_chart(ticker, interval):
    st.iframe(chart_html(ticker, interval, 560), height=560)
    st.caption(
        "Loaded from TradingView with its own data, so prices can differ from the scan. "
        "It does not show the signal levels."
    )


def bar_time_text(ticker, bar_time):
    """Bar open time in the exchange's local timezone."""
    zone = "Asia/Hong_Kong" if str(ticker).upper().startswith("HKEX:") else "America/New_York"
    return bar_time.tz_convert(ZoneInfo(zone)).strftime("%Y-%m-%d %H:%M")


def side_color(value):
    return f"color: {UP if str(value).lower() == 'buy' else DOWN}; font-weight: 600"


def alerts_section(log_path):
    page_heading("Signal log", "TradingView alerts", "Dry-run webhook signals · No orders placed")
    frame = load_signals(log_path)
    if frame.empty:
        st.info(
            f"No alerts in {log_path} yet. Start receiver.py with WEBHOOK_SECRET set and the "
            "HKEX tickers in ALLOWED_TICKERS, then create a TradingView alert with the webhook URL.",
            icon=":material/notifications:",
        )
        return

    received = frame["received_at"].max()
    metric_row(
        "alerts_detail",
        [
            ("Alerts", len(frame)),
            ("Buy", int((frame["side"] == "buy").sum())),
            ("Sell", int((frame["side"] == "sell").sum())),
            ("Tickers", frame["ticker"].nunique()),
            ("Last received (UTC)", "n/a" if pd.isna(received) else f"{received:%Y-%m-%d %H:%M}"),
        ],
    )

    st.subheader("Signals", divider="gray")
    with st.container(horizontal=True, vertical_alignment="bottom", gap="medium"):
        side = st.segmented_control("Side", ["All", "Buy", "Sell"], default="All", required=True)
        tickers = st.multiselect(
            "Tickers", sorted(frame["ticker"].unique()), placeholder="All tickers"
        )
        latest_only = st.checkbox("Only latest per ticker")
        if st.button("Refresh", icon=":material/refresh:"):
            st.rerun()

    shown = frame
    if side in ("Buy", "Sell"):
        shown = shown[shown["side"].str.lower() == side.lower()]
    if tickers:
        shown = shown[shown["ticker"].isin(tickers)]
    if latest_only:
        shown = latest_by_ticker(shown)

    table = pd.DataFrame(
        {
            "Received (UTC)": shown["received_at"].dt.strftime("%Y-%m-%d %H:%M:%S"),
            "Ticker": shown["ticker"],
            "Side": shown["side"].str.capitalize(),
            "Bar time": [
                bar_time_text(ticker, moment)
                for ticker, moment in zip(shown["ticker"], shown["bar_time"])
            ],
            "Fib 1.272": shown["fib_1272"],
            "Fib 1.618": shown["fib_1618"],
        }
    )
    st.caption(
        f"{len(table)} of {len(frame)} alerts match. Bar time is exchange local time "
        "(Hong Kong for HKEX, New York otherwise)."
    )
    st.dataframe(
        table.style.map(side_color, subset=["Side"]),
        hide_index=True,
        width="stretch",
        column_config={
            "Ticker": PINNED,
            "Fib 1.272": st.column_config.NumberColumn(format="%.2f"),
            "Fib 1.618": st.column_config.NumberColumn(format="%.2f"),
        },
    )

    st.subheader("TradingView chart", divider="gray")
    selected = st.selectbox("Ticker", sorted(frame["ticker"].unique()))
    tradingview_chart(selected, "D")


def load_breadth(universe, custom_symbols):
    bar = st.progress(0, text="Loading US symbols…")

    def progress(done, total):
        bar.progress(done / total, text=f"Requested daily prices for {done} of {total} stocks")

    def fallback_progress(done, total):
        bar.progress(done / total, text=f"Checking missing closes against regular-session quotes: {done} of {total}")

    try:
        symbols = list(custom_symbols) if custom_symbols else breadth.universe_symbols(universe)
        history, detail = breadth.scan_breadth(symbols, progress, fallback_progress)
        return symbols, history, detail, time.time()
    finally:
        bar.empty()


# Cache completed results, including membership, rather than the large raw price matrices.
cached_breadth = st.cache_data(ttl=BREADTH_TTL, max_entries=16, show_spinner=False)(load_breadth)


def health_chart(history):
    data = history[["Market health (%)", "Eligible stocks"]].rename_axis("Date").reset_index()
    bands = pd.DataFrame({
        "bottom": [0, 25, 40, 60, 75], "top": [25, 40, 60, 75, 100],
        "color": [DOWN, "#ff9f78", "#e6c16a", "#44c3ae", UP],
    })
    zones = alt.Chart(bands).mark_rect(opacity=0.1).encode(
        y=alt.Y("bottom:Q", title=None, scale=alt.Scale(domain=[0, 100]),
                axis=alt.Axis(values=[0, 25, 40, 60, 75, 100], labelExpr="datum.value + '%'")),
        y2="top:Q", color=alt.Color("color:N", scale=None),
    )
    series = alt.Chart(data).encode(
        x=alt.X("Date:T", title=None), y=alt.Y("Market health (%):Q", title=None),
    )
    hover = alt.selection_point(nearest=True, on="pointerover", fields=["Date"], empty=False, clear="pointerout")
    points = series.mark_circle(size=65, color=ACCENT).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("Date:T", format="%b %d, %Y"),
                 alt.Tooltip("Market health (%):Q", format=".1f"), "Eligible stocks:Q"],
    ).add_params(hover)
    return (zones + series.mark_line(color=ACCENT, strokeWidth=2) + points).properties(height=280)


def breadth_section(universe, text, scan, use_cache):
    page_heading("Market overview", "US market breadth", "Yahoo Finance · Delayed daily prices · Current session may be incomplete")
    custom = ()
    if universe == "Custom US stocks":
        custom = tuple(sorted(set(re.split(r"[,\s]+", text.strip(" ,\t\n").upper()))))
        if not all(re.fullmatch(r"[A-Z]{1,6}(-[A-Z])?", s) for s in custom):
            st.warning("Enter US symbols like AAPL, MSFT or BRK-B, separated by commas or spaces.")
            return
        if len(custom) > 500:
            st.warning("Enter up to 500 distinct symbols.")
            return

    # Keep the current view during filter and chart interactions, even in uncached mode.
    request = (universe, custom)
    active, snapshot = st.session_state.get("breadth_view", (None, None))
    visited = st.session_state.setdefault("breadth_visited", set())
    if active == request and (not scan or use_cache) and time.time() - snapshot[-1] < BREADTH_TTL:
        result = snapshot
    elif scan or universe == "S&P 500" or (use_cache and request in visited):
        try:
            loader = cached_breadth if use_cache else load_breadth
            result = loader(*request)
            st.session_state.breadth_view = (request, result)
            visited.add(request)
        except Exception as exc:
            st.error(f"Could not calculate breadth: {exc}")
            return
    else:
        st.session_state.pop("breadth_view", None)
        with st.container(border=True):
            st.subheader(f"{universe} overview")
            st.write("Compare advancing and declining stocks and explore the full available history of market health.")
            st.caption("Select **Calculate breadth** in the sidebar to load the latest prices.")
        return
    symbols, history, detail, loaded_at = result
    stamp = pd.Timestamp(loaded_at, unit="s", tz=MARKET_TZ)
    st.sidebar.caption(f"Last scan: {stamp:%b %d, %H:%M:%S} ET")
    if use_cache:
        expires = stamp + pd.Timedelta(seconds=BREADTH_TTL)
        st.sidebar.caption(f"Cached until {expires:%H:%M:%S} ET")
    else:
        st.sidebar.caption("Cache off · Calculate breadth fetches fresh data.")
    latest = history.iloc[-1]
    session = history.index[-1]
    previous = history.attrs.get("previous_session")
    last_returned = pd.Timestamp(history.attrs.get("last_returned", session))
    dates = f"{session:%b %d, %Y}"
    if previous is not None:
        dates += f" vs {pd.Timestamp(previous):%b %d, %Y}"
    st.markdown(f"**{universe}** · {dates} · {len(detail)}/{len(symbols)} stocks · {latest['Advancing'] / len(detail):.1%} advancing")
    if last_returned > session:
        st.info(
            f"No usable daily or regular-session prices for {last_returned:%b %d, %Y}. "
            f"Showing the latest available session: {session:%b %d, %Y}."
        )
    elif "Price source" in detail:
        counts = detail["Price source"].value_counts()
        st.info(
            f"Provisional prices for {session:%b %d, %Y}: {counts.get('Regular quote', 0)} regular-market quotes "
            f"and {counts.get('5-minute bar', 0)} last 5-minute bars used in place of missing daily closes. "
            "See Price source in Stock breakdown."
        )
    missing = sorted(set(symbols) - set(detail.index))
    if missing:
        st.warning(f"Partial coverage: {len(missing)} stocks missing one or both session prices.")
        with st.expander("Excluded stocks"):
            st.text(", ".join(missing))
    st.html(health_panel(detail, len(symbols), *breadth.market_health(detail, len(symbols))))
    metric_row("breadth", [
        ("Advancing", int(latest["Advancing"])),
        ("Declining", int(latest["Declining"])),
        ("Unchanged", int(latest["Unchanged"])),
        ("Net advances", f"{latest['Net advances']:+.0f}"),
    ])

    with st.container(border=True):
        with st.container(horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
            st.subheader("Market health (%)", width="content")
            ranges = {
                "1M": 1, "3M": 3, "6M": 6, "1Y": 12, "2Y": 24,
                "5Y": 60, "10Y": 120, "20Y": 240, "MAX": None,
            }
            span = st.segmented_control(
                "Chart range", list(ranges), default="MAX", required=True,
                label_visibility="collapsed", key="breadth_range",
            )
        first_health = history["Market health (%)"].first_valid_index()
        start = first_health if first_health is not None else history.index[0]
        if ranges[span] is not None:
            start = max(start, history.index[-1] - pd.DateOffset(months=ranges[span]))
        visible = history.loc[start:]
        st.caption(f"{visible.index[0]:%b %d, %Y} – {visible.index[-1]:%b %d, %Y} · {len(visible):,} sessions")
        if visible["Market health (%)"].notna().any():
            if st.toggle("Draw Fib retracement", key="health_fib_mode"):
                draw_health_chart(visible, universe, symbols)
            else:
                st.altair_chart(health_chart(visible), width="stretch")
            st.caption("Share above the 50-day average · MAX starts at 80% coverage of today's list. Gaps indicate lower coverage.")
        else:
            st.info("No sessions in this range have 50 days of prices for at least 80% of stocks.")
        st.subheader("Advance/decline line")
        st.line_chart(visible["A/D line"], color=ACCENT, height=290)
    with st.expander("How to read market breadth"):
        st.write("**Health** measures the share above the 50-day average. Very weak: below 25% · Weak: 25–<40% · Neutral: 40–<60% · Strong: 60–<75% · Very strong: ≥75%.")
        st.write("**Daily counts** compare each stock with its previous adjusted close. The A/D line adds advances minus declines each day using today's stock list. Changing the chart range zooms in without resetting the total. Coverage can vary by day.")
    stocks, counts = st.tabs(["Stock breakdown", "Daily counts"])
    with stocks:
        breadth_table(detail)
    with counts:
        st.dataframe(history.iloc[::-1], width="stretch", column_config={
            "Market health (%)": st.column_config.NumberColumn(format="%.1f%%"),
        })


def breadth_table(detail):
    with st.container(horizontal=True, vertical_alignment="bottom"):
        query = st.text_input("Find ticker", placeholder="Search symbols", icon=":material/search:", width=210)
        direction = st.selectbox("Price change", ["All stocks", "Advancing", "Declining", "Unchanged"], width=170)
    matches = detail.index.str.contains(query.strip().upper(), regex=False)
    change = detail["Change (%)"]
    filters = {"Advancing": change > 0, "Declining": change < 0, "Unchanged": change == 0}
    shown = detail.loc[matches & filters.get(direction, True)]
    if shown.empty:
        st.info("No stocks match these filters.")
        return
    st.dataframe(
        shown.rename_axis("Ticker").reset_index().style.map(fill_move, subset=["Change (%)"]),
        hide_index=True, width="stretch",
        column_config={
            col: st.column_config.NumberColumn(format="%+.2f%%" if col == "Change (%)" else "%.2f")
            for col in detail.select_dtypes(include="number")
        },
    )


def parse_tickers(text):
    tickers = []
    for item in re.split(r"[,\s]+", text.upper()):
        if TICKER_PATTERN.match(item) and item not in tickers:
            tickers.append(item)
    return tickers[:MAX_TICKERS]


def level_rules(levels):
    """Labelled horizontal price lines, or None if no level is known."""
    levels = {name: value for name, value in levels.items() if value}
    if not levels:
        return None
    colors = alt.Scale(domain=list(levels), range=[LEVEL_COLORS[name] for name in levels])
    return (
        alt.Chart(pd.DataFrame({"level": list(levels), "value": list(levels.values())}))
        .mark_rule(strokeDash=[5, 4], strokeWidth=1.5)
        .encode(
            y=alt.Y("value:Q", title="Price"),
            color=alt.Color("level:N", title=None, scale=colors, legend=alt.Legend(orient="top", columns=2)),
            tooltip=["level", alt.Tooltip("value:Q", format=",.2f")],
        )
    )


def candles(data, time):
    """Candlestick layers; time is the name of the date or time column."""
    color = alt.condition("datum.Close >= datum.Open", alt.value(UP), alt.value(DOWN))
    scale = alt.Scale(zero=False)
    base = alt.Chart(data).encode(
        x=alt.X(f"{time}:T", title=None),
        color=color,
        tooltip=[f"{time}:T"]
        + [alt.Tooltip(f"{name}:Q", format=",.2f") for name in ("Open", "High", "Low", "Close")],
    )
    return [
        base.mark_rule().encode(y=alt.Y("Low:Q", title="Price", scale=scale), y2="High:Q"),
        base.mark_bar(size=alt.expr(f"clamp(0.6 * width / {len(data)}, 1, 8)")).encode(
            y=alt.Y("Open:Q", title="Price", scale=scale), y2="Close:Q"
        ),
    ]


def price_chart(prices, row, lookback):
    window = prices.tail(lookback).reset_index()
    window.columns = ["date"] + list(window.columns[1:])
    swings = pd.DataFrame(
        [
            {"date": window["date"].iloc[pivot.index], "price": pivot.price, "kind": pivot.kind}
            for pivot in row["pivots"]
        ]
    )
    layers = candles(window, "date")
    if not swings.empty:
        base = alt.Chart(swings).encode(x="date:T", y=alt.Y("price:Q", title="Price"))
        layers.append(base.mark_line(color=MUTED, strokeWidth=1))
        layers.append(
            base.mark_point(filled=True, size=45, color=ACCENT).encode(
                shape=alt.Shape(
                    "kind:N",
                    legend=None,
                    scale=alt.Scale(domain=["high", "low"], range=["triangle-down", "triangle-up"]),
                ),
                tooltip=["date", alt.Tooltip("price:Q", format=",.2f"), "kind"],
            )
        )
    rules = level_rules(
        {
            "Resistance": row["resistance"],
            "Fib 1.618": row["fib_1618"],
            "Fib 2.618": row["fib_2618"],
            "Call wall": row["call_wall"],
            "Gamma zero": row["gamma_flip"],
        }
    )
    if rules is not None:
        layers.append(rules)
    return alt.layer(*layers).resolve_scale(color="independent").properties(height=460)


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
            color=alt.Color("side:N", title=None, scale=alt.Scale(domain=["Calls", "Puts"], range=[UP, DOWN]), legend=alt.Legend(orient="top")),
            tooltip=["strike", "side", alt.Tooltip("exposure:Q", format=",.2f")],
        )
    )
    spot_line = alt.Chart(pd.DataFrame({"value": [spot]})).mark_rule(strokeDash=[5, 4], color=MUTED).encode(x="value:Q")
    return (bars + spot_line).properties(height=300)


@st.cache_data(ttl=30, show_spinner=False)
def load_intraday(source, ticker, refresh_slot):
    """Latest 2-minute bars, refreshed once per 10-second slot."""
    return PROVIDERS[source].intraday(ticker, fresh=True)


def range_status(today, setup):
    """Say in words where the 0.786 setup stands."""
    if setup["side"] is None:
        return "Not ready"
    if not meets_target_minimum(setup):
        return f"Skipped (target {MIN_TARGET_PROFIT_PCT:g}% or less)"
    ended = bool(finished_sessions(today))
    if setup["fill"] is None:
        return "No entry today" if ended else "Wait for entry"
    if setup["fill"] < len(today) - 1:
        reason = exit_after_fill(today, setup["fill"], setup["side"], setup["stop"], setup["target"])[2]
        if reason != "end":
            return "Target hit" if reason == "target" else "Stop hit"
    return "Closed at day end" if ended else "Entry reached"


def side_text(setup):
    return (setup["side"] or "none").capitalize()


def range_trade_table(setups, sessions, results):
    st.subheader("0.786 setup", divider="gray")
    st.caption(f"Entry 0.786 · Target 1.618 · Stop 0.2 · Minimum potential profit >{MIN_TARGET_PROFIT_PCT:g}%")
    table = pd.DataFrame(
        [
            {
                "Ticker": ticker,
                "Side": side_text(setup),
                "Status": range_status(sessions[ticker], setup),
                "Predicted profit (%)": predicted_profit_pct(setup),
                "Predicted stop loss (%)": predicted_stop_loss_pct(setup),
                "High touches": setup["high_touches"],
                "Low touches": setup["low_touches"],
                "Last": results[ticker]["last"],
                "Entry 0.786": setup["entry"],
                "Target 1.618": setup["target"],
                "Stop 0.2": setup["stop"],
                "Day high": setup["day_high"],
                "Day low": setup["day_low"],
            }
            for ticker, setup in setups.items()
        ]
    )
    def signal_text(status):
        rows = table[table["Status"] == status]
        items = []
        for ticker, side, profit in zip(
            rows["Ticker"], rows["Side"], rows["Predicted profit (%)"]
        ):
            setup = setups[ticker]
            action = "BUY" if side == "Long" else "SHORT"
            touches = (
                f"{setup['high_touches']} high touches"
                if side == "Long"
                else f"{setup['low_touches']} low touches"
            )
            price = entry_price(setup)
            if status == "Entry reached":
                items.append(
                    f"{ticker}: CAN {action} NOW at {price:,.2f} "
                    f"({touches}, predicted profit {profit:.2f}%)"
                )
            else:
                items.append(
                    f"{ticker}: READY TO {action} ({touches}), "
                    f"wait for entry at {price:,.2f} "
                    f"(predicted profit {profit:.2f}%)"
                )
        return "; ".join(items)

    if (table["Status"] == "Wait for entry").any():
        st.success(
            f"Ready to buy or short, wait for the 0.786 entry "
            f"(target >{MIN_TARGET_PROFIT_PCT:g}%): " + signal_text("Wait for entry"),
            icon=":material/notifications:",
        )
    if (table["Status"] == "Entry reached").any():
        st.success(
            f"0.786 entry reached (target >{MIN_TARGET_PROFIT_PCT:g}%): "
            + signal_text("Entry reached"),
            icon=":material/bolt:",
        )
    skipped = f"Skipped (target {MIN_TARGET_PROFIT_PCT:g}% or less)"
    table["idle"] = table["Status"].isin(["Not ready", skipped])
    metric_row("day_summary", [
        ("Stocks scanned", len(table)),
        ("Waiting for entry", int((table["Status"] == "Wait for entry").sum())),
        ("Entry reached", int((table["Status"] == "Entry reached").sum())),
        ("Skipped", int((table["Status"] == skipped).sum())),
    ])
    shown = table.sort_values(["idle", "Ticker"]).drop(columns="idle")
    profit_columns = ["Predicted profit (%)", "Predicted stop loss (%)"]
    st.dataframe(
        shown.style.map(fill_move, subset=profit_columns),
        hide_index=True,
        width="stretch",
        column_config={
            "Ticker": PINNED,
            "Predicted profit (%)": st.column_config.NumberColumn(
                format="%.2f%%",
                help="Predicted gain to the 1.618 target from the planned 0.786 entry, or "
                "the actual fill once reached. Before a side is ready, this previews the "
                "average of the long and short potential profits for the current range. "
                "Signals need more than 1%.",
            ),
            "Predicted stop loss (%)": st.column_config.NumberColumn(
                format="%.2f%%",
                help="Predicted loss to the 0.2 stop from the planned 0.786 entry, or the "
                "actual fill once reached. Before a side is ready, this previews the "
                "average of the long and short potential losses for the current range.",
            ),
        }
        | {
            name: st.column_config.NumberColumn(format="%.2f")
            for name in ("Last", "Entry 0.786", "Target 1.618", "Stop 0.2", "Day high", "Day low")
        },
    )
    with st.expander("How the 0.786 setup works"):
        st.write(
            "Repeated tests of the day high indicate a long setup; tests of the low indicate a short. "
            "The opening gap does not matter. Levels use today's range, measured from the low for longs "
            "and the high for shorts. They move until entry, then stay fixed. "
            f"The target must offer more than {MIN_TARGET_PROFIT_PCT:g}% from the planned entry or actual fill."
        )


def range_chart(today, setup):
    data = today.reset_index()
    data.columns = ["time"] + list(data.columns[1:])
    rules = level_rules(
        {
            "Target 1.618": setup["target"],
            "Day high": setup["day_high"],
            "Entry 0.786": setup["entry"],
            "Stop 0.2": setup["stop"],
            "Day low": setup["day_low"],
        }
    )
    return alt.layer(*candles(data, "time"), rules).resolve_scale(color="independent").properties(height=460)


def day_section(source, tickers, settings, auto_refresh=False):
    page_heading("Intraday screener", "Day-trade signals", f"{source} · 2-minute candles · Regular session · 0.786 setup")

    results, setups, sessions, problems = {}, {}, {}, []
    refresh_slot = int(time.time() // AUTO_REFRESH_SECONDS)
    progress = st.progress(0.0, text="Loading data")
    for position, ticker in enumerate(tickers, start=1):
        try:
            previous, today = split_sessions(load_intraday(source, ticker, refresh_slot))
            results[ticker] = evaluate_day(previous, today, settings)
            setups[ticker] = find_range_trade(today, settings)
            sessions[ticker] = today
        except Exception as error:
            problems.append(f"{ticker}: {error}")
        progress.progress(position / len(tickers), text=f"Loaded {ticker}")
    progress.empty()

    show_problems(problems)
    if not results:
        st.error("No ticker could be loaded.")
        return
    if auto_refresh:
        st.caption(
            f"Updated {time.strftime('%H:%M:%S')} · Auto-refresh every {AUTO_REFRESH_SECONDS}s"
        )

    session_day = max(today.index[-1] for today in sessions.values())
    zones = {market_timezone(ticker) for ticker in sessions}
    if zones == {HK_TZ}:
        st.caption(f"Latest candle: {session_day:%Y-%m-%d %H:%M} Hong Kong time.")
        close_text = "15:58 Hong Kong time (11:58 on half days)"
    elif zones == {MARKET_TZ}:
        st.caption(f"Latest candle: {session_day:%Y-%m-%d %H:%M} New York time.")
        close_text = "15:58 New York time (12:58 on half days)"
    else:
        st.caption(
            f"Latest candle: {session_day:%Y-%m-%d %H:%M} exchange time "
            "(Hong Kong for HKEX, New York otherwise)."
        )
        close_text = "15:58 exchange time (11:58 Hong Kong or 12:58 New York on half days)"
    st.info(
        f"Close every day trade by {close_text}, whether or not it hit the target.",
        icon=":material/schedule:",
    )

    range_trade_table(setups, sessions, results)

    st.subheader("Stock detail", divider="gray")
    left, right = st.columns([1, 3], vertical_alignment="bottom")
    selected = left.selectbox("Stock", list(setups))
    view = right.segmented_control(
        "Chart", ["0.786 setup", "TradingView"], default="0.786 setup", required=True
    )
    row, setup = results[selected], setups[selected]
    profit = predicted_profit_pct(setup)
    loss = predicted_stop_loss_pct(setup)
    metric_row(
        "day_detail",
        [
            ("Last", price_text(row["last"])),
            ("Since open", f"{row['since_open_pct']:+.2f}%"),
            ("Status", range_status(sessions[selected], setup)),
            (f"{(setup['side'] or '')} entry 0.786".strip().capitalize(), price_text(setup["entry"])),
            ("Target 1.618", price_text(setup["target"])),
            ("Predicted profit", "n/a" if profit is None else f"{profit:.2f}%"),
            ("Stop 0.2", price_text(setup["stop"])),
            ("Predicted stop loss", "n/a" if loss is None else f"{loss:.2f}%"),
        ],
    )
    if view == "TradingView":
        tradingview_chart(selected, "1")
    else:
        st.altair_chart(range_chart(sessions[selected], setup), width="stretch")


_LOADING = {}
_CACHE_TTL = 3600


def _session_cache(name):
    """Return the live entries of one session cache, dropping expired ones."""
    cache = st.session_state.setdefault("backtest_cache", {}).setdefault(name, {})
    now = time.time()
    for key in [key for key, (stamp, _) in cache.items() if now - stamp > _CACHE_TTL]:
        del cache[key]
    return cache


def _loading_progress(loaded, page):
    """Report paged data loading in the backtest progress bar."""
    bar = _LOADING.get("bar")
    if bar is None:
        return
    estimate = max(_LOADING["estimate"], 1)
    fraction = min(loaded / estimate, 0.98)
    bar.progress(
        _LOADING["base"] + _LOADING["span"] * fraction,
        text=(
            f"Loading {_LOADING['ticker']} from {_LOADING['source']}: "
            f"page {page}, {loaded:,} bars"
        ),
    )


def _backtest_data(source, ticker, setup, days):
    """Load prices or intraday bars once per session, reporting progress."""
    cache = _session_cache("data")
    key = (source, ticker, setup, days)
    if key not in cache:
        provider = PROVIDERS[source]
        if setup == "Day trade":
            value = provider.intraday(ticker, days, progress=_loading_progress)
        else:
            value = provider.prices(ticker, days, progress=_loading_progress)
        cache[key] = (time.time(), value)
    return cache[key][1]


def run_backtest(source, ticker, setup, settings, days, cost_pct, range_trade):
    """Return (trades, first bar, last bar) for one ticker, cached in session."""
    cache = _session_cache("results")
    key = (source, ticker, setup, settings, days, cost_pct, range_trade)
    if key not in cache:
        data = _backtest_data(source, ticker, setup, days)
        if setup == "Day trade":
            value = (
                backtest_day(ticker, data, settings, cost_pct, range_trade=range_trade),
                data.index[0],
                data.index[-1],
            )
        else:
            if len(data) <= settings.lookback + 1:
                raise ValueError("not enough price history for this lookback")
            value = (
                backtest_swing(ticker, data, settings, cost_pct),
                data.index[settings.lookback],
                data.index[-1],
            )
        cache[key] = (time.time(), value)
    return cache[key][1]


def backtest_section(
    source, tickers, setup, settings, days, cost_pct, range_trade=False, starting_capital=DEFAULT_CAPITAL
):
    page_heading("Strategy research", f"Backtest: {setup.lower()}", f"{source} · {days:,} calendar days · {cost_pct:g}% round-trip cost")
    if range_trade:
        st.caption(
            "Entry at Fib 0.786 of the day's range, whatever the gap: long after "
            "repeated tests of the day high, short after repeated tests of the day low. "
            f"Only entries with the Fib 1.618 target more than {MIN_TARGET_PROFIT_PCT:g}% beyond the fill are taken. "
            "Stop: Fib 0.2. Target: Fib 1.618. "
            "Trades that hit neither close 2 minutes before the market shuts."
        )
    elif setup == "Day trade":
        st.caption(
            "Entry: next 2-minute open after a close outside the narrow range, "
            "in the target direction. Stop: other side of the range. Target: Fib 2.618. "
            "Trades that hit neither close at the last candle's open, 2 minutes before the market shuts."
        )
    else:
        st.caption(
            "Entry: next open after the first close above resistance, when the "
            "attempts and washes rules pass. Stop: last swing low. Target: Fib 1.618. "
            "The delta and gamma rules are not tested: there is no past open interest."
        )

    trades, periods, problems = [], [], []
    progress = st.progress(0.0, text="Running backtest")
    for position, ticker in enumerate(tickers, start=1):
        _LOADING.clear()
        _LOADING.update(
            {
                "bar": progress,
                "base": (position - 1) / len(tickers),
                "span": 1 / len(tickers),
                "ticker": ticker,
                "source": source,
                # Massive returns pre- and post-market bars too: about 480 a day;
                # the other sources return regular-session bars only.
                "estimate": (
                    max(days * 5 // 7 * (480 if source == "Massive" else 195), 1)
                    if setup == "Day trade"
                    else 1
                ),
            }
        )
        progress.progress((position - 1) / len(tickers), text=f"Loading {ticker} from {source}...")
        try:
            found, first, last = run_backtest(
                source, ticker, setup, settings, days, cost_pct, range_trade
            )
            trades.extend(found)
            periods.append((first, last))
        except Exception as error:
            problems.append(f"{ticker}: {error}")
        finally:
            _LOADING.clear()
        progress.progress(position / len(tickers), text=f"Tested {ticker}")
    progress.empty()

    show_problems(problems)
    if not periods:
        st.error("No ticker could be tested.")
        return

    first = min(period[0] for period in periods)
    last = max(period[1] for period in periods)
    st.caption(f"Tested {len(periods)} stock(s), {first:%Y-%m-%d} to {last:%Y-%m-%d}.")
    table, stats = summarize_trades(trades, starting_capital)
    if table.empty:
        st.info("The setup produced no trades. Try more history, more tickers or looser rules.")
        return
    table = table.assign(pnl=table["return_pct"].astype(float) / 100.0 * starting_capital)

    def show(value, pattern):
        return "n/a" if value is None else pattern.format(value)

    metric_row(
        "backtest",
        [
            ("Closed trades", stats["trades"]),
            ("Win rate", show(stats["win_rate"], "{:.0f}%")),
            ("Average return", show(stats["average"], "{:+.2f}%")),
            ("Average R", show(stats["average_r"], "{:+.2f}")),
            ("Final assets", show(stats["final_assets"], "{:,.2f}")),
            ("Profit factor", show(stats["profit_factor"], "{:.2f}")),
            ("Largest drawdown", show(stats["drawdown"], "{:.2f} pts")),
            ("Still open", stats["open"]),
        ]
    )
    if stats["trades"] < 30:
        st.warning("Fewer than 30 closed trades: too few to judge whether the setup works.")

    closed = table[table["reason"] != "open"].sort_values("exit_time")
    if not closed.empty:
        st.subheader("Cumulative assets", divider="gray")
        total = closed["return_pct"].astype(float).cumsum()
        curve = pd.DataFrame(
            {
                "time": closed["exit_time"],
                "assets": starting_capital * (1.0 + total / 100.0),
                "total": total,
            }
        )
        initial = pd.DataFrame(
            {
                "time": [closed["entry_time"].min()],
                "assets": [starting_capital],
                "total": [0.0],
            }
        )
        curve = pd.concat([initial, curve], ignore_index=True)
        st.altair_chart(
            alt.Chart(curve)
            .mark_line(point=alt.OverlayMarkDef(color=ACCENT), color=ACCENT)
            .encode(
                x=alt.X("time:T", title=None),
                y=alt.Y(
                    "assets:Q",
                    title=f"Assets (start {starting_capital:,.0f})",
                    scale=alt.Scale(zero=False),
                ),
                tooltip=[
                    alt.Tooltip("time:T", title="Exit time"),
                    alt.Tooltip("assets:Q", title="Assets", format=",.2f"),
                    alt.Tooltip("total:Q", title="Cumulative return", format="+,.2f"),
                ],
            )
            .properties(height=280),
            width="stretch",
        )

    names = {
        "ticker": "Ticker", "side": "Side", "entry_time": "Entry time", "entry": "Entry",
        "stop": "Stop", "target": "Target", "exit_time": "Exit time", "exit": "Exit",
        "reason": "Exit reason", "return_pct": "Return (%)", "r_multiple": "R", "pnl": "P&L",
    }
    shown = table.sort_values("entry_time", ascending=False).rename(columns=names)
    st.subheader("Trades", divider="gray")
    time_format = "YYYY-MM-DD HH:mm" if setup == "Day trade" else "YYYY-MM-DD"
    st.dataframe(
        shown.style.map(color_sign, subset=["Return (%)", "R", "P&L"]),
        hide_index=True,
        width="stretch",
        column_config={
            "Ticker": PINNED,
            **{
                name: st.column_config.NumberColumn(format="%.2f")
                for name in ("Entry", "Stop", "Target", "Exit", "Return (%)", "R", "P&L")
            },
            **{
                name: st.column_config.DatetimeColumn(format=time_format)
                for name in ("Entry time", "Exit time")
            },
        },
    )
    st.download_button("Download trades (CSV)", shown.to_csv(index=False), "backtest.csv", "text/csv", icon=":material/download:")
    st.caption(
        f"Starting capital {starting_capital:,.0f}: each trade is sized at that fixed amount, "
        "so dollar returns add up without compounding. Past results do not predict future ones."
    )
    st.subheader("TradingView chart", divider="gray")
    tradingview_chart(
        st.selectbox("Stock", sorted(table["ticker"].unique())), "1" if setup == "Day trade" else "D"
    )


def swing_section(source, tickers, settings, max_days, auto_refresh=False):
    page_heading("Swing screener", "Swing-trade signals", f"{source} · Daily candles · Price action and options exposure")

    results, loaded, problems = {}, {}, []
    refresh_slot = int(time.time() // AUTO_REFRESH_SECONDS)
    progress = st.progress(0.0, text="Loading data")
    for position, ticker in enumerate(tickers, start=1):
        try:
            prices, chain, chain_error = load(source, ticker, max_days, refresh_slot)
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

    show_problems(problems)
    if not results:
        st.error("No ticker could be loaded.")
        return
    if auto_refresh:
        st.caption(
            f"Updated {time.strftime('%H:%M:%S')} · Auto-refresh every {AUTO_REFRESH_SECONDS}s · Options refresh every 15 min"
        )

    table = pd.DataFrame(
        [
            {
                "Ticker": ticker,
                "Score": row["score"],
                "Close": row["close"],
                "Since open (%)": since_open_pct(loaded[ticker][0].tail(1)),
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

    metric_row(
        "swing_summary",
        [
            ("Stocks scanned", len(table)),
            ("All rules passed", int((table["Score"] == len(RULES)).sum())),
            ("Broke out", int(table["Broke out"].sum())),
            ("Squeeze risk", int((table["Squeeze risk"] == True).sum())),  # noqa: E712 - may hold None
        ]
    )

    st.subheader("Signals", divider="gray")
    with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
        min_score = st.slider("Minimum rules passed", 0, len(RULES), 0, width=240)
        only_breakout = st.checkbox("Only stocks that broke out")
        hide_squeeze = st.checkbox("Hide gamma squeeze risk")
        all_columns = st.toggle("Show all columns")

    shown = table[table["Score"] >= min_score]
    if only_breakout:
        shown = shown[shown["Broke out"]]
    if hide_squeeze:
        shown = shown[shown["Squeeze risk"] != True]  # noqa: E712 - keeps rows without options data
    shown = shown.sort_values(["Score", "Ticker"], ascending=[False, True])

    st.caption(f"{len(shown)} of {len(table)} stocks match")
    st.dataframe(
        shown.style.map(fill_move, subset=["Since open (%)"]),
        hide_index=True,
        width="stretch",
        column_order=None if all_columns else [
            "Ticker", "Score", "Close", "Since open (%)", "Resistance", "Broke out", "Fib 1.618", "Fib 2.618",
            "Call wall", "Delta ratio", "Gamma zero", "Squeeze risk",
        ],
        column_config={
            "Ticker": PINNED,
            "Since open (%)": SINCE_OPEN,
            "Score": st.column_config.ProgressColumn("Rules passed", width=110, min_value=0, max_value=len(RULES), format="%d"),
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
        return

    st.subheader("Stock detail", divider="gray")
    left, right = st.columns([1, 3], vertical_alignment="bottom")
    selected = left.selectbox("Stock", shown["Ticker"].tolist())
    view = right.segmented_control(
        "Chart", ["Signal levels", "TradingView", "Options exposure"], default="Signal levels", required=True
    )
    row = results[selected]
    prices, chain = loaded[selected]

    metric_row(
        "swing_detail",
        [
            ("Close", price_text(row["close"])),
            ("Resistance", price_text(row["resistance"])),
            ("Fib 1.618", price_text(row["fib_1618"])),
            ("Fib 2.618", price_text(row["fib_2618"])),
            ("Gamma zero", price_text(row["gamma_flip"])),
        ]
    )
    st.markdown(" ".join(rule_badge(name, row, chain) for name in RULES))
    if view == "Signal levels":
        st.altair_chart(price_chart(prices, row, settings.lookback), width="stretch")
    elif view == "TradingView":
        tradingview_chart(selected, "D")
    elif chain is None or chain.empty:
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


@st.fragment(run_every=AUTO_REFRESH_SECONDS)
def auto_day_section(source, tickers, settings):
    day_section(source, tickers, settings, auto_refresh=True)


@st.fragment(run_every=AUTO_REFRESH_SECONDS)
def auto_swing_section(source, tickers, settings, max_days):
    swing_section(source, tickers, settings, max_days, auto_refresh=True)


with st.sidebar:
    st.html(BRAND)
    st.html('<div class="eyebrow">Workspace</div>')
    mode = st.radio(
        "Section", ["Market breadth", "Swing trade", "Day trade", "Paper terminal", "Backtest", "TradingView alerts"],
        key="section", label_visibility="collapsed",
    )
    st.divider()
    if mode != "Market breadth":
        st.session_state.pop("breadth_view", None)
    if mode == "Paper terminal":
        st.caption("Simulated NVDA quotes and orders. The paper account resets when you leave this section.")
    else:
        st.html('<div class="eyebrow">Settings</div>')
    alerts_mode = mode == "TradingView alerts"
    auto_refresh = False
    if mode == "Paper terminal":
        terminal = Path(__file__).parent / "terminal" / "dist" / "index.html"
    elif mode == "Market breadth":
        universe = st.selectbox("Stock universe", breadth.UNIVERSES)
        use_cache = st.toggle(
            "Use 1-hour cache", value=st.session_state.get("breadth_cache_enabled", True),
            key="breadth_cache_toggle",
            help="Reuse scans for up to one hour. Turn off and click Calculate breadth to fetch fresh prices and membership.",
        )
        st.session_state.breadth_cache_enabled = use_cache
        if universe == breadth.NASDAQ_LISTED:
            st.caption("Nasdaq-listed equities and ADRs, excluding ETFs, warrants and units. Thousands of symbols can take several minutes to scan.")
        elif universe in breadth.INDEX_SOURCES:
            st.caption("Current index members, including separate share classes. A full scan may take a few minutes.")
        with st.form("breadth"):
            text = st.text_area("US tickers", DEFAULT_TICKERS) if universe == "Custom US stocks" else ""
            scan = st.form_submit_button("Calculate breadth", type="primary", width="stretch")
    elif alerts_mode:
        log_path = st.text_input("Signal log", os.environ.get("SIGNAL_LOG", "signals.jsonl"))
        st.caption("Alerts are read from the file written by receiver.py.")
    else:
        backtesting = mode == "Backtest"
        setup = st.radio("Setup to test", ["Swing trade", "Day trade"]) if backtesting else mode
        range_trade = False
        if backtesting and setup == "Day trade":
            range_trade = st.radio("Day-trade setup", ["Range breakout", "0.786 setup"]) == "0.786 setup"
        source = st.selectbox("Data source", list(PROVIDERS), key="source")
        if source == "Longbridge":
            st.caption(
                "Longbridge codes: `100.HK` or just `100` for HKEX 100, `700.HK` or `700`, "
                "`AAPL.US` or `AAPL`. HKEX sessions run 09:30-12:00 and 13:00-16:00 Hong Kong time."
            )
        if not backtesting:
            auto_refresh = st.toggle(
                f"Auto-fetch every {AUTO_REFRESH_SECONDS} seconds",
                value=True,
                help=(
                    "Refreshes prices, signals and charts in the background. "
                    "Turn off to stop automatic API calls and use Scan instead."
                ),
            )
        default_tickers = DEFAULT_HK_TICKERS if source == "Longbridge" else DEFAULT_TICKERS
        with st.form("scan"):
            ticker_text = st.text_area(
                "Tickers", default_tickers, height=100, key=f"tickers_{source}"
            )
            if backtesting:
                if setup == "Day trade":
                    # Massive and Longbridge keep years of minute bars; the others cap out sooner.
                    history_limits = {
                        "Massive": 365 * 5,
                        "Yahoo Finance": 59,
                        "Tradier": 19,
                        "Demo (synthetic)": 365,
                        "Longbridge": 1095,
                    }
                    history_max = history_limits.get(source, 365)
                    history_default = 365 if source == "Massive" else min(59, history_max)
                    history_days = st.slider(
                        "History (calendar days)", 10, history_max, history_default
                    )
                    if source == "Massive":
                        st.caption("Massive Stocks Starter includes 5 years of 2-minute candles.")
                    elif source == "Longbridge":
                        st.caption(
                            "Longbridge keeps 3 years of HKEX minute bars (8 years from HKD 80,000 in assets); "
                            "finished weeks stay cached, so 3 years takes about 2 minutes to fetch the first time."
                        )
                    else:
                        st.caption("Yahoo has at most 59 days of 2-minute candles, Tradier about 19.")
                else:
                    history_days = 365 * st.slider("History (years)", 1, 10, 5)
                cost_pct = st.number_input("Cost per round trip (%)", 0.0, 2.0, 0.05, 0.01)
                starting_capital = st.number_input(
                    "Starting capital",
                    1000.0,
                    100_000_000.0,
                    DEFAULT_CAPITAL,
                    10_000.0,
                    format="%.0f",
                    help="Default asset money used for the cumulative assets chart and final assets.",
                )
            if setup == "Swing trade":
                with st.expander("Chart rules"):
                    lookback = st.slider("Lookback (trading days)", 40, 250, 120)
                    reversal_pct = st.slider("Swing size (%)", 2.0, 15.0, 5.0, 0.5)
                    tolerance_pct = st.slider("Level tolerance (%)", 0.5, 5.0, 2.0, 0.5)
                    tests = st.slider("Break-through attempts", 1, 8, (3, 5))
                    washes = st.slider("Bottom washes", 1, 8, (3, 4))
                option_rules = {}
                if not backtesting:
                    with st.expander("Options rules"):
                        max_days = st.slider("Option expiries within (days)", 7, 120, 45)
                        option_rules["dex_ratio_min"] = st.slider("Minimum delta ratio", 0.0, 1.0, 0.3, 0.05)
                        option_rules["flip_warn_pct"] = st.slider(
                            "Gamma-zero warning distance (%)", 0.5, 10.0, 3.0, 0.5
                        )
            else:
                max_gap_pct, max_band_pct = 1.0, 1.5
                with st.expander("Day-trade rules"):
                    if backtesting:
                        max_gap_pct = st.slider("Maximum open gap from yesterday's close (%)", 0.1, 5.0, 1.0, 0.1)
                    min_candles = st.slider(
                        "Candles to wait after the open (2-minute)", 1, 120, 1,
                        help="1 means no wait: everything counts from the first candle of the day.",
                    )
                    if backtesting:
                        max_band_pct = st.slider("Maximum range since the open (%)", 0.2, 5.0, 1.5, 0.1)
                    min_touches = st.slider("0.786 setup: touches of the day high or low (at least)", 2, 8, 3)
                    touch_zone_pct = st.slider("0.786 setup: touch distance (% of today's range)", 2.0, 20.0, 10.0, 1.0)
            st.form_submit_button("Run backtest" if backtesting else "Scan", type="primary", width="stretch")

if mode == "Paper terminal":
    if terminal.is_file():
        st.iframe(terminal, alt="AutoTrade Quant paper trading terminal")
    else:
        st.info("Build the paper terminal from the project folder, then refresh this page.")
        st.code("npm --prefix terminal ci\nnpm --prefix terminal run build", language="powershell")
    st.stop()

if mode == "Market breadth":
    breadth_section(universe, text, scan, use_cache)
    st.stop()

if alerts_mode:
    alerts_section(log_path)
    st.stop()

tickers = parse_tickers(ticker_text)
if not tickers:
    st.info("Enter at least one ticker in the sidebar.")
    st.stop()

if setup == "Day trade":
    day_settings = DaySettings(max_gap_pct, min_candles, max_band_pct, min_touches, touch_zone_pct)
    if backtesting:
        backtest_section(
            source, tickers, setup, day_settings, history_days, cost_pct, range_trade, starting_capital
        )
    elif auto_refresh:
        auto_day_section(source, tickers, day_settings)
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
    backtest_section(
        source, tickers, setup, settings, history_days, cost_pct, starting_capital=starting_capital
    )
    st.stop()

(auto_swing_section if auto_refresh else swing_section)(
    source, tickers, settings, max_days
)
