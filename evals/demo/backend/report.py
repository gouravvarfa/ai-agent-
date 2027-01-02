from backend.sizing import calc_qty
from backend.strategy import should_buy


def row(symbol, closes, capital=100000):
    entry = closes[-1]
    return {"symbol": symbol, "buy": should_buy(closes), "qty": calc_qty(capital, 1, entry, entry * 0.95)}
