import hmac
import logging
from typing import Literal, Optional

from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel

from app.broker import DryRunBroker, FutuBroker
from app.config import load_settings
from app.risk import RiskError, RiskGuard

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("webhook")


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
    app = FastAPI()

    def authorized(secret: str) -> bool:
        return bool(settings.webhook_secret) and hmac.compare_digest(secret, settings.webhook_secret)

    def execute(sig: Signal) -> None:
        try:
            qty = guard.quantity(sig.price, broker.lot_size(sig.symbol))
            order_id = broker.place(sig.symbol, sig.side, sig.price, qty)
            (guard.positions.add if sig.side == "buy" else guard.positions.discard)(sig.symbol)
            log.info("order %s %s %s qty=%s tp=%s sl=%s", order_id, sig.side, sig.symbol, qty, sig.tp, sig.sl)
        except Exception:
            log.exception("order failed for %s", sig)

    @app.post("/webhook")
    def webhook(sig: Signal, tasks: BackgroundTasks):
        if not authorized(sig.secret):
            raise HTTPException(401, "bad secret")
        try:
            guard.check(sig.symbol, sig.side, sig.bar_time)
        except RiskError as e:
            log.warning("rejected: %s", e)
            raise HTTPException(409, str(e))
        tasks.add_task(execute, sig)  # reply fast; TradingView times out at ~3s
        return {"status": "accepted"}

    @app.post("/halt")
    def halt(body: dict):
        if not authorized(str(body.get("secret", ""))):
            raise HTTPException(401, "bad secret")
        guard.halted = True
        return {"halted": True}

    return app


app = create_app()
