import logging

log = logging.getLogger("broker")


class DryRunBroker:
    def lot_size(self, symbol: str) -> int:
        return 100

    def status(self) -> dict:
        return {"mode": "DRY_RUN", "connected": False, "detail": "Dry run: OpenD is not contacted"}

    def place(self, symbol: str, side: str, price: float, qty: int) -> str:
        log.info("DRY RUN %s %s qty=%s @ %s", side, symbol, qty, price)
        return "dry-run"


class FutuBroker:
    """Futu OpenD wrapper. Requires OpenD running and `pip install futu-api`."""

    def __init__(self, host: str, port: int, env: str):
        from futu import OpenQuoteContext, OpenSecTradeContext, TrdEnv, TrdMarket

        self._real = env == "REAL"
        self._env = TrdEnv.REAL if self._real else TrdEnv.SIMULATE
        self._quote = OpenQuoteContext(host=host, port=port)
        self._trade = OpenSecTradeContext(filter_trdmarket=TrdMarket.HK, host=host, port=port)

    def status(self) -> dict:
        from futu import RET_OK

        out = {"mode": "REAL" if self._real else "SIMULATE", "connected": False}
        ret, state = self._quote.get_global_state()
        if ret != RET_OK:
            out["detail"] = str(state)
            return out
        out.update(
            connected=True,
            quote_login=bool(state.get("qot_logined")),
            trade_login=bool(state.get("trd_logined")),
            hk_market=state.get("market_hk"),
            version=state.get("server_ver"),
        )
        ret, sub = self._quote.query_subscription(is_all_conn=True)
        if ret == RET_OK:
            out["subscriptions"] = {"used": sub.get("total_used"), "remaining": sub.get("remain")}
        return out

    def lot_size(self, symbol: str) -> int:
        from futu import RET_OK

        ret, data = self._quote.get_market_snapshot([symbol])
        if ret != RET_OK:
            raise RuntimeError(f"snapshot failed: {data}")
        return int(data["lot_size"][0])

    def place(self, symbol: str, side: str, price: float, qty: int) -> str:
        from futu import RET_OK, TrdSide

        trd_side = TrdSide.BUY if side == "buy" else TrdSide.SELL
        ret, data = self._trade.place_order(
            price=price, qty=qty, code=symbol, trd_side=trd_side, trd_env=self._env
        )
        if ret != RET_OK:
            raise RuntimeError(f"order failed: {data}")
        return str(data["order_id"][0])
