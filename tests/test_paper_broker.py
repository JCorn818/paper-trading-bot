from bot.paper_broker import PaperBroker


def test_buy_shares():
    broker = PaperBroker(starting_cash=1000)

    broker.buy("AAPL", 2, 100)

    assert broker.cash == 800
    assert broker.positions["AAPL"] == 2


def test_sell_shares():
    broker = PaperBroker(starting_cash=1000)

    broker.buy("AAPL", 2, 100)
    broker.sell("AAPL", 1, 100)

    assert broker.cash == 900
    assert broker.positions["AAPL"] == 1


def test_cannot_overspend():
    broker = PaperBroker(starting_cash=100)

    try:
        broker.buy("AAPL", 2, 100)
        assert False
    except ValueError:
        assert True


def test_cannot_oversell():
    broker = PaperBroker(starting_cash=1000)

    try:
        broker.sell("AAPL", 1, 100)
        assert False
    except ValueError:
        assert True