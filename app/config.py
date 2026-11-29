import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    webhook_secret: str
    allowed_symbols: frozenset
    max_notional_hkd: float
    futu_host: str
    futu_port: int
    futu_env: str  # SIMULATE or REAL
    dry_run: bool  # log only, never contact broker


def load_settings() -> Settings:
    return Settings(
        webhook_secret=os.environ.get("WEBHOOK_SECRET", ""),
        allowed_symbols=frozenset(
            s.strip() for s in os.environ.get("ALLOWED_SYMBOLS", "HK.00100").split(",") if s.strip()
        ),
        max_notional_hkd=float(os.environ.get("MAX_NOTIONAL_HKD", "20000")),
        futu_host=os.environ.get("FUTU_HOST", "127.0.0.1"),
        futu_port=int(os.environ.get("FUTU_PORT", "11111")),
        futu_env=os.environ.get("FUTU_ENV", "SIMULATE").upper(),
        dry_run=os.environ.get("DRY_RUN", "true").lower() != "false",
    )
