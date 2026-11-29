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
