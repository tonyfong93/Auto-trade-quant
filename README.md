# Auto-trade-quant

A swing-signal screener dashboard for US stocks, plus a TradingView signal
script and a dry-run webhook receiver. Nothing here places orders.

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

Open http://localhost:8501. Enter tickers in the sidebar and press **Scan**.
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
- **Demo (synthetic)**: fake data for trying the dashboard offline.

The **Section** switch at the top of the sidebar chooses between the swing
screener, the day-trade signals and the backtest.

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

### Day-trade signals

Uses 2-minute candles from the regular session (09:30-16:00 New York time).
"Yesterday" is the previous session and "today" is the latest one in the data.

| Rule | Check | Result |
| ---- | ----- | ------ |
| 1 | Target | Open above yesterday's close: target is yesterday's low + 2.618 x yesterday's range. Open below: yesterday's high - 2.618 x the range. No signal if the open is already at or beyond the target |
| 2 | Gap | No signal if the open is more than 1% from yesterday's close |
| 3 | Breakout ready | Today's high-to-low range is at most 1.5% of the open, counted from the first candle |

**Signal** means rules 1 and 2 both allow a trade. **Breakout ready** is
reported separately, and stocks with both are listed in a banner. The 1% and
1.5% values are sidebar settings, and so is an optional wait after the open. Intraday data is cached for one minute;
press **Scan** to refresh.

**0.786 setup** is a separate setup, listed in its own table. It
ignores the gap. The day high or low that price keeps testing sets the side:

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
| Otherwise | Held until stop or target | Closed at the last candle's open, 2 minutes before the market shuts (15:58, or 12:58 on half days) |

- The day trade column is the **Range breakout** setup. Choose **0.786 setup** in
  the sidebar to test that one instead, with the rules listed above. It fills at
  the entry level, using levels from the candles before it, or at the open if price
  jumps across it. The entry candle can hit the stop but not the target.
- Other entries fill at the next bar's open. If one bar touches both stop and target,
  the stop is counted. A bar opening beyond a level fills at its open.
- Each stock holds one swing trade at a time, or takes one day trade per setup per day.
- Swing trades still open at the end are listed but left out of the statistics.
- Wall attempts and delta (rules 3 and 4) are not tested, because the data
  sources here provide no past open interest.
- Yahoo has about 60 days of 2-minute candles and Tradier about 20 days.
  Massive history depends on the plan.
- Returns are summed over equal-sized trades, after the cost setting. Past
  results do not predict future ones.

## Run the receiver

```sh
export WEBHOOK_SECRET="$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')"
echo "$WEBHOOK_SECRET"   # paste this into the indicator's "Webhook secret" input
python3 receiver.py
```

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

TradingView only delivers webhooks to public URLs on ports 80 or 443, so put
the receiver behind an HTTPS reverse proxy or tunnel that forwards to
`127.0.0.1:8080`. Use HTTPS, because the secret travels in the request body.
Recreate the alert whenever the script or its inputs change.

## Tests

```sh
python3 -m unittest discover -s tests -v
```
