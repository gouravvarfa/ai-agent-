"""How many shares to take for a given risk."""


def calc_qty(capital, risk_pct, entry, stop):
    """Shares so that the loss at the stop is risk_pct of the capital."""
    return int(capital * risk_pct / 100 / abs(entry - stop))
