"""Indicators over a list of closing prices, oldest first."""


def rsi(closes, period=14):
    """Relative strength index (simple averages), or None when there are too few prices."""
    if len(closes) <= period:
        return None
    moves = [b - a for a, b in zip(closes[-period - 1:], closes[-period:])]
    gains = sum(m for m in moves if m > 0)
    losses = -sum(m for m in moves if m < 0)
    return 100.0 if losses == 0 else 100 - 100 / (1 + gains / losses)
