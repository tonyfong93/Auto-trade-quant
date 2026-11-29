import math


class RiskError(Exception):
    pass


class RiskGuard:
    """Rejects duplicate alerts, unknown symbols, and oversized or inconsistent trades."""

    def __init__(self, allowed_symbols, max_notional_hkd: float):
        self.allowed_symbols = allowed_symbols
        self.max_notional_hkd = max_notional_hkd
        self._seen = set()
        self.positions = set()
        self.halted = False

    def check(self, symbol: str, side: str, bar_time: int) -> None:
        if self.halted:
            raise RiskError("trading halted")
        if symbol not in self.allowed_symbols:
            raise RiskError(f"symbol {symbol} not allowed")
        key = (symbol, side, bar_time)
        if key in self._seen:
            raise RiskError("duplicate alert")
        if side == "buy" and symbol in self.positions:
            raise RiskError("already in position")
        if side == "sell" and symbol not in self.positions:
            raise RiskError("no position to sell")
        self._seen.add(key)

    def quantity(self, price: float, lot_size: int) -> int:
        lots = math.floor(self.max_notional_hkd / (price * lot_size))
        if lots < 1:
            raise RiskError("max notional too small for one board lot")
        return lots * lot_size
