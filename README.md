# Auto-trade-quant

TradingView (Pine Script alert) -> FastAPI webhook -> risk checks -> Futu OpenD -> HKEX.

## Setup
```
pip install -r requirements.txt
cp .env.example .env   # set WEBHOOK_SECRET
set -a; . ./.env; set +a
uvicorn app.webhook:app --port 8000
```
Defaults are safe: `DRY_RUN=true` only logs orders. To use Futu paper trading, run OpenD, set
`DRY_RUN=false`, `FUTU_ENV=SIMULATE`. Switch to `REAL` only after paper testing.

## Dashboard
Open `http://localhost:8000/` and sign in with `WEBHOOK_SECRET`. It shows live signals (accepted, rejected,
filled, failed), open positions, config, OpenD status (login, HK market, subscription quota) and a
halt/resume button. It refreshes every 3 seconds. Signals are kept in memory (last 200) and reset on restart.

## Futu OpenD
1. Download OpenD from Futu (OpenAPI page), log in with your Futu ID, and complete the OpenAPI agreement in the app.
2. Keep the default listen address `127.0.0.1:11111` (do not expose it publicly).
3. Verify: `python scripts/check_futu.py HK.00100` prints the quote, lot size and your accounts
   (SIMULATE accounts are listed separately from real ones).
4. Then set `DRY_RUN=false` and `FUTU_ENV=SIMULATE` in `.env`.

## TradingView
1. Add `pine/fib_swing.pine` to a chart of HKEX:100 (15m or 1h), set the same secret in the inputs.
2. Create an alert: condition = the indicator, "Any alert() function call", webhook URL = `https://<public-host>/webhook`.
   Requires 2FA and a public HTTPS endpoint (port 443); use Cloudflare Tunnel/ngrok for testing.
   Leave the message box as is; the script builds the JSON.

## Strategy
Up-swing >= 3% (pivot low then pivot high): buy when price crosses back above the 0.618 retracement;
take profit at the 1.272 extension, stop at the swing low. Sell alerts fire on TP/SL.
Note: TP/SL are only sent as alert fields; exits happen via the sell alert, not broker bracket orders.

## Tests
`python -m pytest`
