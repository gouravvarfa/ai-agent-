from backend.report import row
from backend.sizing import calc_qty


def test_row():
    r = row("DEMO", list(range(100, 130)))
    assert r["symbol"] == "DEMO" and r["buy"] is True and r["qty"] > 0


def test_quantity():
    assert calc_qty(100000, 1, 100, 95) == 200
