from bot.paper_broker import PaperBroker
from bot.risk import RiskManager
from bot.strategy import generate_signal
from backtesting.backtester import Backtester


def test_backtester_generates_signals():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    backtester = Backtester(generate_signal, risk, broker)

    prices = [90, 100, 110]

    signals, result = backtester.run("AAPL", prices, 100, 1)

    assert signals == ["SELL", "HOLD", "BUY"]
    assert result.starting_cash == 1000
    assert result.ending_cash == 890
    assert result.trades == 1
    assert result.profit_loss == 0


def test_backtester_executes_buy():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    backtester = Backtester(generate_signal, risk, broker)

    prices = [110]

    signals, result = backtester.run("AAPL", prices, 100, 2)

    assert broker.positions["AAPL"] == 2
    assert broker.cash == 780
    assert result.trades == 1
    assert result.profit_loss == 0


def test_backtester_rejects_buy_over_risk_limit():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=100)
    backtester = Backtester(generate_signal, risk, broker)

    prices = [110]

    signals, result = backtester.run("AAPL", prices, 100, 2)

    assert broker.positions == {}
    assert broker.cash == 1000
    assert result.trades == 0
    assert result.profit_loss == 0


def test_backtester_does_not_oversell():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    backtester = Backtester(generate_signal, risk, broker)

    prices = [90]

    signals, result = backtester.run("AAPL", prices, 100, 1)

    assert broker.positions == {}
    assert broker.cash == 1000
    assert result.trades == 0
    assert result.profit_loss == 0

def test_backtester_handles_empty_prices():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    backtester = Backtester(generate_signal, risk, broker)

    signals, result = backtester.run("AAPL", [], 100, 1)

    assert signals == []
    assert result.starting_cash == 1000
    assert result.ending_cash == 1000
    assert result.trades == 0
    assert result.profit_loss == 0
def test_backtester_uses_only_previous_prices_for_rolling_average():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    backtester = Backtester(generate_signal, risk, broker)

    prices = [10, 10, 10, 15]

    signals, result = backtester.run(
        "AAPL",
        prices,
        moving_average=None,
        shares=1,
        moving_average_period=3,
    )

    assert signals == ["HOLD", "HOLD", "HOLD", "BUY"]
    assert broker.positions["AAPL"] == 1
    assert result.trades == 1
