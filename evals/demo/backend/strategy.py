"""Decides whether a stock qualifies."""
from backend.indicators import rsi

RSI_ENTRY = 60


def should_buy(closes):
    value = rsi(closes)
    return value is not None and value > RSI_ENTRY
