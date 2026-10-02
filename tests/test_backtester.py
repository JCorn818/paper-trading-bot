from bot.paper_broker import PaperBroker
from bot.risk import RiskManager
from bot.strategy import generate_signal
from backtesting.backtester import Backtester


def test_backtester_generates_signals():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    backtester = Backtester(generate_signal, risk, broker)

    prices = [90, 100, 110]

    signals = backtester.run("AAPL", prices, 100, 1)

    assert signals == ["SELL", "HOLD", "BUY"]


def test_backtester_executes_buy():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    backtester = Backtester(generate_signal, risk, broker)

    prices = [110]

    backtester.run("AAPL", prices, 100, 2)

    assert broker.positions["AAPL"] == 2
    assert broker.cash == 780


def test_backtester_rejects_buy_over_risk_limit():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=100)
    backtester = Backtester(generate_signal, risk, broker)

    prices = [110]

    backtester.run("AAPL", prices, 100, 2)

    assert broker.positions == {}
    assert broker.cash == 1000


def test_backtester_does_not_oversell():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    backtester = Backtester(generate_signal, risk, broker)

    prices = [90]

    backtester.run("AAPL", prices, 100, 1)

    assert broker.positions == {}
    assert broker.cash == 1000