
from datetime import datetime, timezone

import pytest

from bot.paper_simulator import PaperSimulator, PaperTrade


@pytest.fixture
def simulator():
    return PaperSimulator(starting_cash=1_000.0)


@pytest.fixture
def timestamp():
    return datetime(2026, 10, 26, 14, 30, tzinfo=timezone.utc)


def test_starts_with_configured_cash(simulator):
    assert simulator.cash == 1_000.0
    assert simulator.starting_cash == 1_000.0
    assert simulator.positions == {}
    assert simulator.trades == []


def test_rejects_invalid_starting_cash():
    for value in (0, -1, float("nan"), float("inf"), True):
        with pytest.raises(ValueError):
            PaperSimulator(starting_cash=value)


def test_buy_records_trade_and_updates_cash(
    simulator, timestamp
):
    trade = simulator.process_candle(
        "aapl", timestamp, 100.0, "BUY", shares=3
    )

    assert isinstance(trade, PaperTrade)
    assert trade.symbol == "AAPL"
    assert trade.side == "BUY"
    assert trade.shares == 3
    assert trade.total == 300.0
    assert simulator.cash == 700.0
    assert simulator.positions == {"AAPL": 3}
    assert len(simulator.trades) == 1


def test_sell_records_trade_and_updates_cash(
    simulator, timestamp
):
    simulator.process_candle(
        "AAPL", timestamp, 100.0, "BUY", shares=4
    )

    later = datetime(2026, 10, 26, 14, 35, tzinfo=timezone.utc)
    trade = simulator.process_candle(
        "AAPL", later, 120.0, "SELL", shares=2
    )

    assert trade is not None
    assert trade.total == 240.0
    assert simulator.cash == 840.0
    assert simulator.positions == {"AAPL": 2}
    assert len(simulator.trades) == 2


def test_rejects_buy_that_exceeds_cash(
    simulator, timestamp
):
    trade = simulator.process_candle(
        "AAPL", timestamp, 500.0, "BUY", shares=3
    )

    assert trade is None
    assert simulator.cash == 1_000.0
    assert simulator.positions == {}
    assert simulator.trades == []


def test_rejects_selling_more_shares_than_owned(
    simulator, timestamp
):
    trade = simulator.process_candle(
        "AAPL", timestamp, 100.0, "SELL", shares=1
    )

    assert trade is None
    assert simulator.cash == 1_000.0
    assert simulator.positions == {}
    assert simulator.trades == []


def test_duplicate_candle_cannot_execute_twice(
    simulator, timestamp
):
    first = simulator.process_candle(
        "AAPL", timestamp, 100.0, "BUY", shares=2
    )
    second = simulator.process_candle(
        "AAPL", timestamp, 100.0, "BUY", shares=2
    )

    assert first is not None
    assert second is None
    assert simulator.cash == 800.0
    assert simulator.positions == {"AAPL": 2}
    assert len(simulator.trades) == 1


def test_hold_does_not_create_trade(simulator, timestamp):
    trade = simulator.process_candle(
        "AAPL", timestamp, 100.0, "HOLD"
    )

    assert trade is None
    assert simulator.cash == 1_000.0
    assert simulator.trades == []


def test_invalid_inputs_are_rejected(simulator, timestamp):
    with pytest.raises(ValueError, match="symbol"):
        simulator.process_candle(
            " ", timestamp, 100.0, "BUY"
        )

    with pytest.raises(ValueError, match="Price"):
        simulator.process_candle(
            "AAPL", timestamp, 0, "BUY"
        )

    with pytest.raises(ValueError, match="Shares"):
        simulator.process_candle(
            "AAPL", timestamp, 100.0, "BUY", shares=0
        )

    with pytest.raises(ValueError, match="Signal"):
        simulator.process_candle(
            "AAPL", timestamp, 100.0, "WAIT"
        )


def test_portfolio_value_and_profit_loss(
    simulator, timestamp
):
    simulator.process_candle(
        "AAPL", timestamp, 100.0, "BUY", shares=4
    )

    prices = {"AAPL": 125.0}

    assert simulator.portfolio_value(prices) == 1_100.0
    assert simulator.profit_loss(prices) == 100.0


def test_missing_holding_price_is_rejected(
    simulator, timestamp
):
    simulator.process_candle(
        "AAPL", timestamp, 100.0, "BUY", shares=2
    )

    with pytest.raises(ValueError, match="Missing latest price"):
        simulator.portfolio_value({})


def test_invalid_latest_price_is_rejected(
    simulator, timestamp
):
    simulator.process_candle(
        "AAPL", timestamp, 100.0, "BUY", shares=2
    )

    with pytest.raises(ValueError, match="Invalid latest price"):
        simulator.portfolio_value({"AAPL": float("nan")})
