from fastapi.testclient import TestClient

from app.config import Settings
from app.webhook import create_app


class FakeBroker:
    def __init__(self):
        self.orders = []

    def lot_size(self, symbol):
        return 100

    def status(self):
        return {"mode": "SIMULATE", "connected": True}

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


def test_dashboard_api_requires_key_and_lists_events():
    c, _ = make()
    assert c.get("/api/state").status_code == 401
    c.post("/webhook", json=sig())
    c.post("/webhook", json=sig())  # duplicate -> rejected
    h = {"X-API-Key": "s3cret"}
    s = c.get("/api/state", headers=h).json()
    assert [e["status"] for e in s["events"]] == ["rejected", "filled"]
    assert s["positions"] == ["HK.00100"]
    assert c.get("/api/opend", headers=h).json()["connected"] is True


def test_halt_blocks_trading_and_resumes():
    c, _ = make()
    h = {"X-API-Key": "s3cret"}
    assert c.post("/api/halt", json={"halted": True}, headers=h).json() == {"halted": True}
    assert c.post("/webhook", json=sig()).status_code == 409
    c.post("/api/halt", json={"halted": False}, headers=h)
    assert c.post("/webhook", json=sig(bar_time=2)).status_code == 200
    assert c.get("/").status_code == 200
