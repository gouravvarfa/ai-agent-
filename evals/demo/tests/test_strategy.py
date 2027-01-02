from backend.indicators import rsi
from backend.strategy import should_buy


def test_rising_prices_qualify():
    assert should_buy(list(range(1, 30)))


def test_falling_prices_do_not():
    assert not should_buy(list(range(30, 1, -1)))


def test_too_few_prices():
    assert rsi([1, 2, 3]) is None and not should_buy([1, 2, 3])
