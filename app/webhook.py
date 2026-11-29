import hmac
import logging
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.broker import DryRunBroker, FutuBroker
from app.config import load_settings
from app.risk import RiskError, RiskGuard

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("webhook")

INDEX = Path(__file__).parent / "static" / "index.html"


class Signal(BaseModel):
    secret: str
    symbol: str
    side: Literal["buy", "sell"]
    price: float
    tp: Optional[float] = None
    sl: Optional[float] = None
    bar_time: int


def create_app(settings=None, broker=None) -> FastAPI:
    settings = settings or load_settings()
    if broker is None:
        broker = (
            DryRunBroker()
            if settings.dry_run
            else FutuBroker(settings.futu_host, settings.futu_port, settings.futu_env)
        )
    guard = RiskGuard(settings.allowed_symbols, settings.max_notional_hkd)
    events = deque(maxlen=200)  # newest first
    app = FastAPI()

    def authorized(secret: str) -> bool:
        return bool(settings.webhook_secret) and hmac.compare_digest(secret, settings.webhook_secret)

    def record(sig: Signal, status: str, detail: str = "") -> dict:
        ev = {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "symbol": sig.symbol,
            "side": sig.side,
            "price": sig.price,
            "tp": sig.tp,
            "sl": sig.sl,
            "qty": None,
            "status": status,
            "detail": detail,
        }
        events.appendleft(ev)
        return ev

    def execute(sig: Signal, ev: dict) -> None:
        try:
            qty = guard.quantity(sig.price, broker.lot_size(sig.symbol))
            order_id = broker.place(sig.symbol, sig.side, sig.price, qty)
            (guard.positions.add if sig.side == "buy" else guard.positions.discard)(sig.symbol)
            ev.update(status="dry-run" if order_id == "dry-run" else "filled", qty=qty, detail=f"order {order_id}")
            log.info("order %s %s %s qty=%s tp=%s sl=%s", order_id, sig.side, sig.symbol, qty, sig.tp, sig.sl)
        except Exception as e:
            ev.update(status="failed", detail=str(e))
            log.exception("order failed for %s", sig)

    @app.post("/webhook")
    def webhook(sig: Signal, tasks: BackgroundTasks):
        if not authorized(sig.secret):
            raise HTTPException(401, "bad secret")
        try:
            guard.check(sig.symbol, sig.side, sig.bar_time)
        except RiskError as e:
            log.warning("rejected: %s", e)
            record(sig, "rejected", str(e))
            raise HTTPException(409, str(e))
        ev = record(sig, "accepted")
        tasks.add_task(execute, sig, ev)  # reply fast; TradingView times out at ~3s
        return {"status": "accepted"}

    def require_key(key: Optional[str]) -> None:
        if not authorized(key or ""):
            raise HTTPException(401, "bad key")

    @app.get("/api/state")
    def state(x_api_key: Optional[str] = Header(None)):
        require_key(x_api_key)
        return {
            "halted": guard.halted,
            "positions": sorted(guard.positions),
            "events": list(events),
            "config": {
                "symbols": sorted(settings.allowed_symbols),
                "max_notional_hkd": settings.max_notional_hkd,
                "dry_run": settings.dry_run,
            },
        }

    @app.get("/api/opend")
    def opend(x_api_key: Optional[str] = Header(None)):
        require_key(x_api_key)
        try:
            return broker.status()
        except Exception as e:
            return {"mode": settings.futu_env, "connected": False, "detail": str(e)}

    @app.post("/api/halt")
    def halt(body: dict, x_api_key: Optional[str] = Header(None)):
        require_key(x_api_key)
        guard.halted = bool(body.get("halted", True))
        return {"halted": guard.halted}

    @app.get("/")
    def index():
        return FileResponse(INDEX)

    return app


app = create_app()
