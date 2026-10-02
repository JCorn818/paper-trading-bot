from bot.portfolio import Portfolio


def test_add_position():
    portfolio = Portfolio(cash=1000)

    portfolio.add_position("AAPL", 2, 100)

    assert portfolio.cash == 800
    assert portfolio.positions["AAPL"] == 2


def test_remove_position():
    portfolio = Portfolio(cash=1000)

    portfolio.add_position("AAPL", 2, 100)
    portfolio.remove_position("AAPL", 1, 100)

    assert portfolio.cash == 900
    assert portfolio.positions["AAPL"] == 1


def test_total_value():
    portfolio = Portfolio(cash=1000)

    portfolio.add_position("AAPL", 2, 100)

    prices = {"AAPL": 150}

    assert portfolio.total_value(prices) == 1100


def test_cannot_overspend():
    portfolio = Portfolio(cash=100)

    try:
        portfolio.add_position("AAPL", 2, 100)
        assert False
    except ValueError:
        assert True


def test_cannot_oversell():
    portfolio = Portfolio(cash=1000)

    try:
        portfolio.remove_position("AAPL", 1, 100)
        assert False
    except ValueError:
        assert True