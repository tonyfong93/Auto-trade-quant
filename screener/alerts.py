"""Read the dry-run signal log written by receiver.py."""

import json
import os

import pandas as pd

COLUMNS = ["received_at", "ticker", "side", "bar_time", "fib_1272", "fib_1618"]


def load_signals(path):
    """Return the log as a DataFrame, newest first. Bad lines are skipped."""
    rows = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(entry, dict):
                    continue
                rows.append({name: entry.get(name) for name in COLUMNS})

    frame = pd.DataFrame(rows, columns=COLUMNS)
    if frame.empty:
        return frame
    frame["received_at"] = pd.to_datetime(frame["received_at"], utc=True, errors="coerce")
    frame["bar_time"] = pd.to_datetime(
        pd.to_numeric(frame["bar_time"], errors="coerce"), unit="ms", utc=True, errors="coerce"
    )
    frame["fib_1272"] = pd.to_numeric(frame["fib_1272"], errors="coerce")
    frame["fib_1618"] = pd.to_numeric(frame["fib_1618"], errors="coerce")
    frame = frame.dropna(subset=["ticker", "side", "bar_time"])
    return frame.sort_values("received_at", ascending=False, na_position="last").reset_index(drop=True)


def latest_by_ticker(frame):
    """Keep the most recently received signal for each ticker."""
    if frame.empty:
        return frame
    ordered = frame.sort_values("received_at", ascending=False, na_position="last")
    return ordered.drop_duplicates("ticker", keep="first").reset_index(drop=True)
