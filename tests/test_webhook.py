from fastapi.testclient import TestClient

from app.config import Settings
from app.webhook import create_app


class FakeBroker:
    def __init__(self):
        self.orders = []

    def lot_size(self, symbol):
        return 100

    def place(self, symbol, side, price, qty):
        self.orders.append((symbol, side, price, qty))
        return "1"


def make():
    s = Settings("s3cret", frozenset({"HK.00100"}), 20000, "h", 1, "SIMULATE", True)
    broker = FakeBroker()
    return TestClient(create_app(s, broker)), broker


def sig(**kw):
    d = dict(secret="s3cret", symbol="HK.00100", side="buy", price=50.0, bar_time=1)
    d.update(kw)
    return d


def test_buy_sizes_to_lot():
    c, b = make()
    assert c.post("/webhook", json=sig()).status_code == 200
    assert b.orders == [("HK.00100", "buy", 50.0, 400)]


def test_bad_secret_and_symbol_rejected():
    c, b = make()
    assert c.post("/webhook", json=sig(secret="x")).status_code == 401
    assert c.post("/webhook", json=sig(symbol="HK.00700")).status_code == 409
    assert b.orders == []


def test_duplicate_and_sell_without_position():
    c, _ = make()
    assert c.post("/webhook", json=sig(side="sell")).status_code == 409
    assert c.post("/webhook", json=sig()).status_code == 200
    assert c.post("/webhook", json=sig()).status_code == 409
