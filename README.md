# Auto-trade-quant

A swing-signal screener dashboard for US and Hong Kong stocks, plus a
TradingView signal script and a dry-run webhook receiver. Nothing here places
orders.

## Contents

- `pine/range_break_fib.pine`: indicator that alerts when price closes outside a
  prior range of at least 3% and projects 1.272 / 1.618 Fibonacci targets.
- `receiver.py`: HTTP receiver for those alerts (Python 3.9+, standard library only).
- `dashboard.py` and `screener/`: web dashboard that screens a watchlist.
- `tests/`: tests for the receiver and the screener calculations.

## Screener dashboard

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/streamlit run dashboard.py
```

Open http://localhost:8501. The **Market breadth** homepage loads the S&P 500
automatically. For swing or day-trade signals, choose the section, enter tickers
in the sidebar and press **Scan**.
Data sources:

- **Yahoo Finance**: delayed, unofficial data fetched with `yfinance`.
- **Massive** (formerly Polygon.io): needs an API key, and a paid options plan
  for the chain data. Set it before starting the dashboard, and never commit it:

  ```sh
  export MASSIVE_API_KEY="your-key"
  ```

  Daily prices are requested from Massive first. If the plan does not cover
  stock prices, or its rate limit is hit, prices come from Yahoo Finance
  instead. Set `MASSIVE_BASE_URL` only if the API address changes from
  `https://api.massive.com`.
- **Tradier**: needs an API token from a Tradier account. Set it before
  starting the dashboard, and never commit it:

  ```sh
  export TRADIER_TOKEN="your-token"
  export TRADIER_SANDBOX=1   # only if it is a sandbox (delayed data) token
  ```

  On Streamlit Community Cloud, add keys and tokens under the app's
  **Settings > Secrets** instead, for example `MASSIVE_API_KEY = "your-key"`.
- **Longbridge**: HKEX and US stocks through the Longbridge OpenAPI (the
  `longbridge` Python package). Create an OpenAPI application at
  <https://open.longbridge.com/> and turn on the quote permission for the
  account, then set its App Key, App Secret and Access Token before starting
  the dashboard, or copy `.env.example` to `.env` in this folder and fill it in
  (`.env` is already ignored by git). Never commit them:

  ```sh
  export LONGBRIDGE_APP_KEY="your-app-key"
  export LONGBRIDGE_APP_SECRET="your-app-secret"
  export LONGBRIDGE_ACCESS_TOKEN="your-access-token"
  ```

  ```powershell
  $env:LONGBRIDGE_APP_KEY = "your-app-key"
  $env:LONGBRIDGE_APP_SECRET = "your-app-secret"
  $env:LONGBRIDGE_ACCESS_TOKEN = "your-access-token"
  ```

  ```
  # .env in the project folder
  LONGBRIDGE_APP_KEY=your-app-key
  LONGBRIDGE_APP_SECRET=your-app-secret
  LONGBRIDGE_ACCESS_TOKEN=your-access-token
  ```

  Tickers can be written Longbridge style (`100.HK`, `700.HK`, `AAPL.US`), or
  as `HKEX:100` / `0100.HK`; a bare HKEX number such as `100` is a Hong Kong
  stock and a bare US symbol such as `AAPL` is a US stock. Choosing Longbridge
  fills the Tickers box with an HKEX watchlist starting with `100`, `700` and
  `9988`. HKEX intraday bars use Hong Kong time and sessions (09:30-12:00 and
  13:00-16:00). Daily history starts in 2004-06 for HKEX; minute history reaches
  back to 2008-11, limited to 3 years for accounts under HKD 80,000 and 8 years
  at HKD 80,000 or more. The API returns at most 1000 bars per request, so the
  provider fetches in date windows and spaces requests to stay under 60 per 30
  seconds. Longbridge does not provide an options chain here, so the swing
  screener's options rules are skipped.
- **Demo (synthetic)**: fake data for trying the dashboard offline.

The **Section** switch at the top of the sidebar chooses between the swing
screener, day-trade signals, market breadth, paper terminal, backtest and TradingView alerts.

The live **Swing trade** and **Day trade** pages auto-fetch fresh data every
10 seconds by default. The **Auto-fetch every 10 seconds** toggle in the
sidebar turns this off; **Scan** still applies edited tickers and rule
settings. Prices and signals refresh on every poll, while options chains stay
cached for 15 minutes to limit API calls. Auto-fetch does not run on the
backtest page. With Longbridge, each poll refreshes every ticker, so long
watchlists take longer and use more of the API quota.

The rule settings are in the folded groups in the sidebar. Colors are set in
`.streamlit/config.toml`, card layout and animations in `screener/style.py`. The
pages adapt to phones and tablets.

**Stock detail** can switch to a TradingView chart (daily for swing, 1-minute for
day trade). It loads from TradingView in your browser with TradingView's own
data, so prices can differ from the scan. The signal levels appear only on the
dashboard's own chart.

**Since open (%)** in both signal tables is the price change from the latest
session's open to its last price, or its close once the market has shut. It is
filled green for a rise and red for a fall, stronger from 1% and again from 3%.
It is the stock's move, not the profit of a trade, so a short gains when it is red.

### Paper terminal · React, TypeScript and Tailwind CSS

Use Node.js 22.12+ from the project root. For standalone development:

```sh
npm --prefix terminal ci
npm --prefix terminal run dev
```

Open the Vite URL printed in the console. For a recording or to use the
**Paper terminal** sidebar section, run `npm --prefix terminal run build`.
This type-checks the app and creates a single offline `terminal/dist/index.html`.
Open it directly in Chrome or refresh the Streamlit dashboard. Rebuild after edits.

The simulation starts with 50 NVDA shares at $182.16. Quotes update once per
second, or ten times per second with the high-frequency switch enabled. Each
order is for 1–100 shares. After a simulated 320 ms acknowledgement, market orders
fill at the opposite best quote. Limits rest until marketable and can be cancelled
under **Portfolio**. Confirmation acknowledges an order; a toast indicates a fill.
The mock assumes full fills, no queue or fees, and no impact on displayed depth.
Total P&L includes realized and unrealized changes. Reloading resets the account.

**10-second recording checklist** (use a 60 fps capture):

| Time | Action and visual check |
| --- | --- |
| 0–2 s | Enable the 10 ticks/sec switch. Watch the right-anchored bars and fixed number columns. Flashes should clear without stacking. |
| 2–4 s | Hover and click an ask. Check the price copies immediately. Switch sides, then choose Market. |
| 4–6 s | Double-click submit. Look for one fill, an immediate lock, spinner, checkmark and reset. Only P&L should count smoothly. |
| 6–10 s | Submit a second market order. Verify one grouped toast, hover to pause, then release to resume dismissal. |

For a separate accessibility pass, enable reduced motion. Check that controls
remain keyboard-accessible, side and status labels stay visible and the toast
still expires. Inspect the browser's Performance timeline for missed frames
and layout shifts during the recording.

### US market breadth

Choose **Market breadth**, pick a **Stock universe** and click **Calculate breadth**:

- [S&P 500](https://github.com/datasets/s-and-p-500-companies) or
  [Nasdaq-100](https://github.com/Gary-Strauss/NASDAQ100_Constituents): current index members.
- **Nasdaq-listed stocks**: equity listings and ADRs selected by security type
  from the [Nasdaq Trader directory](https://www.nasdaqtrader.com/dynamic/symdir/nasdaqlisted.txt).
  Excludes ETFs, test issues, preferred shares, warrants, rights and units.
  This exchange scan is not the official Nasdaq Composite membership list.
  It can take several minutes to download thousands of price histories.
- **Custom US stocks**: up to 500 tickers in Yahoo notation, e.g. `BRK-B`.

Each listed share class counts separately. **Use 1-hour cache** is on by
default. The dashboard reuses successful scans for up to one hour per universe
or distinct custom ticker list. The sidebar shows the scan and expiry times in
New York time. For fresh membership and prices, turn the toggle off and click
**Calculate breadth**. Chart controls and filters use the displayed snapshot.

Each stock with adjusted Yahoo Finance prices for both latest sessions counts
once as advancing, declining or unchanged. The current session may be partial.
If the latest daily close is missing, the scanner checks the regular-market
quote and then the last available 5-minute regular-session bar for that New York
date. These provisional prices are labeled in **Stock breakdown**. They require
a matching previous raw and adjusted close and no intervening reported dividend
or split. If the entire latest row is still empty, the dashboard identifies the
previous session used. Gaps inside historical data are never filled.
The advance/decline line adds each day's advances minus declines over all
available sessions using the same current list. Moving average percentages include only
stocks with a full 20, 50 or 200 sessions of prices for that average.

**Market health (市場健康度)** rates medium-term participation in the selected
list by the percentage above the 50-day average. The dashboard's scale is very
weak below 25%, weak from 25%, neutral from 40%, strong from 60%, and very
strong from 75%. A rating requires 50-session data for at least 80% of the list.
The **Market health (%)** chart requests Yahoo Finance's maximum daily history.
**MAX** starts on the first date that meets the coverage threshold. Older values
use today's stock list, not historical index membership, so newer listings and
missing data affect the start date. Sessions below 80% coverage appear as gaps.
The range selector (1M through 20Y, or MAX) zooms both the health
and advance/decline charts. **Daily counts** includes the percentage and number
of eligible stocks for each session.

#### Draw a Fibonacci retracement

Enable **Draw Fib retracement** above the market health chart. Click or tap
twice to place the anchors, or drag from start to end. Placement is free by
default. **Snap to health line** locks each anchor to a measured session value.
Drag either endpoint to edit, use **Reverse** to swap the anchors, or select
**Clear drawing** to start over. With the chart focused, arrow keys move the
cursor, Enter places an anchor, Esc cancels and Delete clears.

The labels show the Fib ratio and corresponding health percentage. Level 0
is the second anchor and level 1 is the first. Dashed lines mark extensions
at **1.618**, **2.618** and **3.618** beyond the first anchor. Projections
outside 0–100% are listed below the chart. One drawing per stock universe
is kept in the current browser tab. If a shorter range hides an anchor, zoom
out to see the drawing again.

### Day-trade signals

Uses 2-minute candles from the regular session (09:30-16:00 New York time, or
09:30-12:00 and 13:00-16:00 Hong Kong time for HKEX stocks). "Yesterday" is the
previous session and "today" is the latest one in the data.

The live day-trade page shows only the **0.786 setup** table below; the
range-breakout signal table is hidden. The range-breakout setup can still be
tested on the **Backtest** page, where its settings remain in the sidebar.

While **Auto-fetch every 10 seconds** is on, intraday data is fetched again
every 10 seconds; press **Scan** to apply new tickers or rule settings.

**0.786 setup** ignores the gap. The day high or low that price keeps testing
sets the side:

| | Long | Short |
| - | ---- | ----- |
| Ready | Day high touched at least 3 times, counted from the first candle | Day low touched at least 3 times, counted from the first candle |
| Fib levels | From today's low (0) to today's high (1) | Mirrored: from today's high (0) to today's low (1) |
| Entry | Fib 0.786, reached from above or below | Same |
| Target | Fib 1.618, above the day high | Fib 1.618, below the day low |
| Stop | Fib 0.2, near the day low | Fib 0.2, near the day high |

If both edges have enough touches, the one with more sets the side. With equal
counts there is no trade until one leads.

A touch is a visit within 10% of today's range from the high or low; price must
move 25% of the range away before the next one counts. The touches, distance and
optional wait are sidebar settings. Levels move with the range until the entry is
reached, then stay fixed.

A live 0.786 signal needs the Fib 1.618 target to be more than 1% beyond the
planned entry, or beyond the actual fill once the entry is reached. This is the
same rule the 0.786 backtest uses. Setups whose target is too close are marked
**Skipped** instead of being signalled. **Predicted profit (%)** shows the
profit available to the target at the planned entry or actual fill. The 0.786
signal banners list each stock and whether it is ready to buy or short (with
its high or low touch count), or can be bought or shorted now, along with the
entry price and predicted profit. **Predicted stop loss (%)** shows the
negative move to the Fib 0.2 stop; profit cells are shaded green and
stop-loss cells red. Before a side is ready, the table previews the
average of the long and short potential profits and losses for the current
day's range.

Close every day trade before the market shuts, whether or not it hit the target.
The page shows this reminder; it does not close trades for you.

### Swing screener

Swings are found with a zigzag: a turn counts once price reverses by the
**Swing size**. Each stock gets a score out of four rules:

| Rule | Check | Passes when |
| ---- | ----- | ----------- |
| 1 | Break-through attempts | 3-5 swing highs turned back within the tolerance of resistance (the highest swing high in the lookback) |
| 3 | Wall attempts | 3-5 swing highs turned back at the call wall (the strike with the most call gamma) |
| 4 | Delta | Net delta exposure is positive and the delta ratio (net / gross, from -1 to 1) is at least the minimum |
| 7 | Washes | 3-4 swing lows in the lower half of the lookback range |

Shown but not scored:

- **Fib 1.618 / 2.618** (rule 2): extensions of the base, measured from the
  lookback low to resistance.
- **Squeeze risk** (rule 5): price is within the warning distance of the
  gamma-zero level, or net gamma is negative. **Gamma zero** is the price where
  net gamma exposure changes sign, with open interest and volatility held fixed.
- **Delta and gamma exposure by strike** (rule 6): choose
  **Options exposure** under **Stock detail**.

Exposure is computed from open interest with Black-Scholes greeks, counting
calls as positive and puts as negative. It does not know who is long or short
each contract, so treat it as an estimate. All thresholds are sidebar settings.
The 3-4 wave entry is left to your reading of the swing chart.

### Backtest

Replays a setup on past bars with the rule settings from the sidebar.

| | Swing trade | Day trade |
| - | ----------- | --------- |
| Entry signal | First close above resistance with rules 1 and 7 passing | First close outside the narrow range, from the second candle on, in the target direction, with rules 1 and 2 passing |
| Stop | Last confirmed swing low | Other side of the range |
| Target | Fib 1.618 | Fib 2.618 |
| Otherwise | Held until stop or target | Closed at the last candle's open, 2 minutes before the market shuts (15:58 exchange time; 12:58 New York or 11:58 Hong Kong on half days) |

- The day trade column is the **Range breakout** setup. Its rules are: 1) Target:
  open above yesterday's close projects yesterday's low + 2.618 x yesterday's
  range (mirrored below), and no signal if the open is already at or beyond the
  target. 2) Gap: no signal if the open is more than 1% from yesterday's close.
  3) Breakout ready: today's high-to-low range is at most 1.5% of the open,
  counted from the first candle. The trade enters on the first close outside
  that narrow range, in the target direction, from the second candle on.
- Choose **0.786 setup** in the sidebar to test that one instead, with the rules
  listed above. It fills at
  the entry level, using levels from the candles before it, or at the open if price
  jumps across it. The entry candle can hit the stop but not the target. Entries
  whose Fib 1.618 target is not more than 1% beyond the fill price are skipped,
  matching the live 0.786 signal rule.
- Other entries fill at the next bar's open. If one bar touches both stop and target,
  the stop is counted. A bar opening beyond a level fills at its open.
- Each stock holds one swing trade at a time, or takes one day trade per setup per day.
- Swing trades still open at the end are listed but left out of the statistics.
- Wall attempts and delta (rules 3 and 4) are not tested, because the data
  sources here provide no past open interest.
- Yahoo has about 60 days of 2-minute candles and Tradier about 20 days.
  Massive Stocks Starter has 5 years: the day-trade history slider follows the
  chosen source, and the progress bar shows the page and bar count while Massive
  loads the candles. Longbridge has 3 years of HKEX minute
  history (8 years from HKD 80,000 in assets), so its day-trade history slider
  goes up to 1095 days; requests are made in weekly date windows so each stays
  under the 1000 bar limit. Finished weekly windows stay cached, so widening
  the range only fetches the newly reached older weeks. Fetching 3 years takes
  about 2 minutes the first time.
- HKEX tickers (for example `100`, `100.HK` or `HKEX:100`) are replayed on
  Hong Kong time, 09:30-12:00 and 13:00-16:00, with the day's last candle at
  15:58; the "in progress" check for today's session also uses Hong Kong time.
- Returns are summed over equal-sized trades, after the cost setting. The
  **Cumulative assets** chart, the **P&L** column and the **Final assets** card
  use **Starting capital** (default 100,000): each trade is sized at that fixed
  amount, so dollar returns add up without compounding. Past results do not
  predict future ones.

To backtest HKEX stock 100 with Longbridge:

1. Copy `.env.example` to `.env` and fill in your App Key, App Secret and Access
   Token (or set the three `LONGBRIDGE_*` environment variables), then restart
   the dashboard.
2. Choose **Backtest** under **Section** and **Day trade** or **Swing trade**
   under **Setup to test**.
3. Choose **Longbridge** under **Data source**. The Tickers box fills with the
   HKEX watchlist starting with `100`; edit it to just `100` to test only that
   stock.
4. Pick the history length and click **Run backtest**. For HKEX day trades the
   2-minute candles run 09:30-12:00 and 13:00-16:00 Hong Kong time, and trades
   are reported in Hong Kong time.

### TradingView alerts

Select **TradingView alerts** under **Section** to see the signals that
`receiver.py` logged from TradingView webhook alerts. The sidebar's **Signal
log** field points at the log file (`SIGNAL_LOG`, default `signals.jsonl`).

The page shows totals, filters by side and ticker, and can keep only the latest
alert per ticker. Bar times are shown in the exchange's local time (Hong Kong
for `HKEX:` tickers) and received times are UTC. The embedded TradingView chart
maps `HKEX:700` or `0700.HK` to the `HKEX:700` symbol with Hong Kong time, so
an HKEX data subscription supplies the chart.

## Run the receiver

```sh
export WEBHOOK_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
echo "$WEBHOOK_SECRET"   # paste this into the indicator's "Webhook secret" input
export ALLOWED_TICKERS="HKEX:700,HKEX:9988,HKEX:3690"   # your HKEX watchlist
python3 receiver.py
```

In PowerShell, set the same variables with `$env:WEBHOOK_SECRET = "..."` and
`$env:ALLOWED_TICKERS = "HKEX:700,HKEX:9988,HKEX:3690"`.

| Variable          | Default         | Purpose                                   |
| ----------------- | --------------- | ----------------------------------------- |
| `WEBHOOK_SECRET`  | none (required) | Shared secret expected in each alert body |
| `ALLOWED_TICKERS` | `HKEX:100`      | Comma-separated TradingView ticker IDs    |
| `HOST`            | `127.0.0.1`     | Bind address                              |
| `PORT`            | `8080`          | Bind port                                 |
| `SIGNAL_LOG`      | `signals.jsonl` | Where accepted signals are appended       |

Send a test alert locally:

```sh
curl -s -X POST http://127.0.0.1:8080/webhook -d '{
  "secret": "'"$WEBHOOK_SECRET"'", "ticker": "HKEX:100", "side": "buy",
  "bar_time": "1766620800000", "fib_1272": "12.72", "fib_1618": "16.18"}'
```

Responses:

| Status | Meaning                                                       |
| ------ | ------------------------------------------------------------- |
| 200    | `logged`, or `duplicate` for a repeat of ticker + side + bar  |
| 400    | Invalid JSON, ticker not allowed, bad side, time or target    |
| 401    | Missing or wrong secret                                       |
| 404    | Path is not `/webhook`                                        |
| 413    | Body larger than 4096 bytes                                   |

## Connect TradingView

1. Add `pine/range_break_fib.pine` to the chart and set its **Webhook secret**
   input to the same value as `WEBHOOK_SECRET`.
2. Create an alert on the indicator with the condition **Any alert() function call**.
3. Set the alert's webhook URL to `https://<your-host>/webhook`.

The alert sends the chart's TradingView ticker ID, so the same IDs (for
example `HKEX:700`) must be listed in `ALLOWED_TICKERS`. The new alert then
appears in the dashboard's **TradingView alerts** section.

TradingView only delivers webhooks to public URLs on ports 80 or 443, so put
the receiver behind an HTTPS reverse proxy or tunnel that forwards to
`127.0.0.1:8080`. Use HTTPS, because the secret travels in the request body.
Recreate the alert whenever the script or its inputs change.

## Tests

```sh
python3 -m unittest discover -s tests -v
```
