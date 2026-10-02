import pytest

from bot.engine import TradingEngine
from bot.paper_broker import PaperBroker
from bot.risk import RiskManager


def test_buy_approved():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    engine = TradingEngine(None, risk, broker)

    result = engine.process_signal("AAPL", "BUY", 2, 100)

    assert result is True
    assert broker.cash == 800
    assert broker.positions["AAPL"] == 2


def test_buy_rejected_by_risk():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=100)
    engine = TradingEngine(None, risk, broker)

    result = engine.process_signal("AAPL", "BUY", 2, 100)

    assert result is False
    assert broker.cash == 1000
    assert broker.positions == {}


def test_sell_approved():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    engine = TradingEngine(None, risk, broker)

    broker.buy("AAPL", 2, 100)

    result = engine.process_signal("AAPL", "SELL", 1, 100)

    assert result is True
    assert broker.cash == 900
    assert broker.positions["AAPL"] == 1


def test_hold_does_nothing():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    engine = TradingEngine(None, risk, broker)

    result = engine.process_signal("AAPL", "HOLD", 2, 100)

    assert result is False
    assert broker.cash == 1000
    assert broker.positions == {}


def test_invalid_signal():
    broker = PaperBroker(starting_cash=1000)
    risk = RiskManager(max_trade_value=500)
    engine = TradingEngine(None, risk, broker)

    with pytest.raises(ValueError):
        engine.process_signal("AAPL", "INVALID", 1, 100)