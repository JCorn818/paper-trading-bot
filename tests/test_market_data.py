import pytest

from bot.market_data import MarketData


def test_set_and_get_price():
    market = MarketData()

    market.set_price("AAPL", 150)

    assert market.get_price("AAPL") == 150


def test_multiple_prices():
    market = MarketData()

    market.set_price("AAPL", 150)
    market.set_price("MSFT", 400)

    assert market.get_price("AAPL") == 150
    assert market.get_price("MSFT") == 400


def test_invalid_price():
    market = MarketData()

    with pytest.raises(ValueError):
        market.set_price("AAPL", 0)


def test_negative_price():
    market = MarketData()

    with pytest.raises(ValueError):
        market.set_price("AAPL", -10)


def test_unknown_symbol():
    market = MarketData()

    with pytest.raises(ValueError):
        market.get_price("AAPL")