# Auto-trade-quant

TradingView signal script plus a dry-run webhook receiver. The receiver only
validates and logs alerts. It does not place orders.

## Contents

- `pine/range_break_fib.pine`: indicator that alerts when price closes outside a
  prior range of at least 3% and projects 1.272 / 1.618 Fibonacci targets.
- `receiver.py`: HTTP receiver for those alerts (Python 3.9+, standard library only).
- `tests/`: receiver tests.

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
