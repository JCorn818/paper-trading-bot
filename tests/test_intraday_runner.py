
from datetime import datetime, timedelta, timezone

import pytest

from bot.intraday_data import IntradayCandle
from bot.intraday_runner import IntradayRunner
from bot.paper_simulator import PaperSimulator


@pytest.fixture
def simulator():
    return PaperSimulator(starting_cash=10_000.0)


@pytest.fixture
def runner(simulator):
    return IntradayRunner(
        simulator=simulator,
        moving_average_period=3,
        shares=1,
    )


def make_candles(prices, start=None):
    """Build predictable candles for testing."""

    if start is None:
        start = datetime(2026, 10, 26, 14, 30, tzinfo=timezone.utc)

    candles = []

    for index, price in enumerate(prices):
        timestamp = start + timedelta(minutes=5 * index)
        candles.append(
            IntradayCandle(
                timestamp=timestamp,
                open=float(price),
                high=float(price),
                low=float(price),
                close=float(price),
                volume=1000,
            )
        )

    return candles


def test_waits_until_enough_previous_prices_exist(runner):
    results = runner.process_candles(
        "AAPL",
        make_candles([100, 101, 102]),
    )

    assert len(results) == 3
    assert [result.signal for result in results] == [
        "HOLD",
        "HOLD",
        "HOLD",
    ]
    assert all(result.moving_average is None for result in results)


def test_uses_only_previous_prices_for_moving_average(runner):
    results = runner.process_candles(
        "AAPL",
        make_candles([100, 100, 100, 110]),
    )

    last_result = results[-1]

    assert last_result.moving_average == 100.0
    assert last_result.signal == "BUY"
    assert last_result.trade_executed is True


def test_duplicate_candles_are_ignored(runner):
    candles = make_candles([100, 100, 100, 110])

    first_results = runner.process_candles("AAPL", candles)
    second_results = runner.process_candles("AAPL", candles)

    assert len(first_results) == 4
    assert second_results == []
    assert len(runner.results) == 4
    assert len(runner.simulator.trades) == 1


def test_candles_are_processed_in_timestamp_order(runner):
    candles = make_candles([100, 101, 102, 110])
    out_of_order = [candles[3], candles[0], candles[2], candles[1]]

    results = runner.process_candles("AAPL", out_of_order)

    assert len(results) == 4
    assert [
        result.timestamp for result in results
    ] == sorted(candle.timestamp for candle in candles)


def test_runner_tracks_latest_price_and_portfolio(runner):
    runner.process_candles(
        "AAPL",
        make_candles([100, 100, 100, 110]),
    )

    assert runner.latest_prices["AAPL"] == 110.0

    # One share was bought at 110; remaining cash is 9890.
    assert runner.simulator.cash == 9_890.0
    assert runner.portfolio_value() == 10_000.0


def test_rejects_invalid_moving_average_period(simulator):
    with pytest.raises(ValueError, match="Moving-average period"):
        IntradayRunner(simulator, moving_average_period=1)


def test_rejects_invalid_share_count(simulator):
    with pytest.raises(ValueError, match="Shares"):
        IntradayRunner(simulator, shares=0)


def test_rejects_empty_symbol(runner):
    with pytest.raises(ValueError, match="symbol"):
        runner.process_candles(" ", make_candles([100]))


def test_newer_candles_can_be_processed_after_first_fetch(runner):
    start = datetime(2026, 10, 26, 14, 30, tzinfo=timezone.utc)

    first = runner.process_candles(
        "AAPL",
        make_candles([100, 100, 100], start),
    )

    later_start = start + timedelta(minutes=15)
    second = runner.process_candles(
        "AAPL",
        make_candles([110], later_start),
    )

    assert len(first) == 3
    assert len(second) == 1
    assert second[0].signal == "BUY"
    assert len(runner.results) == 4
