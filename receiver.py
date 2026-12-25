"""Dry-run receiver for TradingView webhook alerts.

Validates each alert, drops duplicates and appends accepted signals to a JSONL
log. It never places orders.
"""

import hmac
import json
import math
import os
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY_BYTES = 4096
WEBHOOK_PATH = "/webhook"
SIDES = ("buy", "sell")
TARGET_FIELDS = ("fib_1272", "fib_1618")


class ValidationError(ValueError):
    pass


def parse_signal(payload, allowed_tickers):
    """Return a normalised signal dict, or raise ValidationError."""
    if not isinstance(payload, dict):
        raise ValidationError("payload must be a JSON object")

    ticker = payload.get("ticker")
    if ticker not in allowed_tickers:
        raise ValidationError("ticker is not in the allowlist")

    side = payload.get("side")
    if side not in SIDES:
        raise ValidationError("side must be 'buy' or 'sell'")

    try:
        bar_time = int(payload.get("bar_time"))
    except (TypeError, ValueError):
        raise ValidationError("bar_time must be an integer timestamp") from None
    if bar_time <= 0:
        raise ValidationError("bar_time must be positive")

    signal = {"ticker": ticker, "side": side, "bar_time": bar_time}
    for field in TARGET_FIELDS:
        try:
            value = float(payload.get(field))
        except (TypeError, ValueError):
            raise ValidationError(f"{field} must be a number") from None
        if not math.isfinite(value):
            raise ValidationError(f"{field} must be finite")
        signal[field] = value
    return signal


def signal_key(signal):
    return (signal["ticker"], signal["side"], signal["bar_time"])


class SignalLog:
    """Append-only JSONL log that also rejects repeats of the same bar signal."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._seen = set()
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    try:
                        self._seen.add(signal_key(json.loads(line)))
                    except (ValueError, KeyError, TypeError):
                        continue

    def record(self, signal):
        """Write the signal and return True, or return False if already seen."""
        key = signal_key(signal)
        with self._lock:
            if key in self._seen:
                return False
            entry = dict(signal)
            entry["received_at"] = datetime.now(timezone.utc).isoformat()
            entry["dry_run"] = True
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry) + "\n")
            self._seen.add(key)
            return True


def make_handler(secret, allowed_tickers, signal_log):
    secret_bytes = secret.encode("utf-8")

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status, body):
            data = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != WEBHOOK_PATH:
                return self._reply(404, {"error": "not found"})

            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                return self._reply(411, {"error": "Content-Length required"})
            if length < 0 or length > MAX_BODY_BYTES:
                self.close_connection = True
                return self._reply(413, {"error": "payload too large"})

            try:
                payload = json.loads(self.rfile.read(length))
            except ValueError:
                return self._reply(400, {"error": "body is not valid JSON"})

            supplied = payload.get("secret") if isinstance(payload, dict) else None
            if not isinstance(supplied, str) or not hmac.compare_digest(
                supplied.encode("utf-8"), secret_bytes
            ):
                return self._reply(401, {"error": "unauthorized"})

            try:
                signal = parse_signal(payload, allowed_tickers)
            except ValidationError as error:
                return self._reply(400, {"error": str(error)})

            if signal_log.record(signal):
                return self._reply(200, {"status": "logged", "dry_run": True})
            return self._reply(200, {"status": "duplicate"})

        def log_message(self, format, *args):
            # Request bodies carry the shared secret, so only log the status line.
            print(f"{self.address_string()} {format % args}")

    return Handler


def build_server(host, port, secret, allowed_tickers, log_path):
    if not secret:
        raise ValueError("a non-empty webhook secret is required")
    handler = make_handler(secret, frozenset(allowed_tickers), SignalLog(log_path))
    return ThreadingHTTPServer((host, port), handler)


def main():
    secret = os.environ.get("WEBHOOK_SECRET", "")
    if not secret:
        raise SystemExit("Set WEBHOOK_SECRET before starting the receiver.")
    tickers = [
        item.strip()
        for item in os.environ.get("ALLOWED_TICKERS", "HKEX:100").split(",")
        if item.strip()
    ]
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    log_path = os.environ.get("SIGNAL_LOG", "signals.jsonl")

    server = build_server(host, port, secret, tickers, log_path)
    print(f"Dry-run receiver on http://{host}:{port}{WEBHOOK_PATH} for {tickers}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
