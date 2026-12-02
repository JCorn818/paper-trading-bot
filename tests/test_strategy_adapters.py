from datetime import datetime, timedelta, timezone

import pytest

from bot.intraday_data import IntradayCandle
from bot.strategy_adapters import (
    breakout,
    candlestick,
    get_strategy,
    list_strategies,
    moving_average_crossover,
)

START = datetime(2026, 1, 1, tzinfo=timezone.utc)


def candles_from_closes(closes):
    return [
        IntradayCandle(
            timestamp=START + timedelta(days=i),
            open=c, high=c + 1, low=c - 1, close=c, volume=1000,
        )
        for i, c in enumerate(closes)
    ]


def test_crossover_buys_only_on_the_cross_candle():
    flat_then_up = [100.0] * 25 + [130.0]
    result = moving_average_crossover(candles_from_closes(flat_then_up))

    assert result.signal == "BUY"

    # One candle later the fast average is still above, but no new cross.
    later = moving_average_crossover(candles_from_closes(flat_then_up + [131.0]))

    assert later.signal == "HOLD"


def test_crossover_sells_on_downward_cross():
    flat_then_down = [100.0] * 25 + [70.0]

    assert moving_average_crossover(candles_from_closes(flat_then_down)).signal == "SELL"


def test_crossover_holds_without_enough_data_or_cross():
    assert moving_average_crossover(candles_from_closes([100.0] * 5)).signal == "HOLD"
    assert moving_average_crossover(candles_from_closes([100.0] * 30)).signal == "HOLD"


def test_crossover_validates_periods():
    with pytest.raises(ValueError):
        moving_average_crossover(candles_from_closes([1.0] * 30), fast=20, slow=10)


def test_breakout_signals():
    base = [100.0] * 20

    up = breakout(candles_from_closes(base + [120.0]))
    down = breakout(candles_from_closes(base + [80.0]))
    inside = breakout(candles_from_closes(base + [100.0]))

    assert up.signal == "BUY"
    assert down.signal == "SELL"
    assert inside.signal == "HOLD"
    assert breakout(candles_from_closes(base[:5])).signal == "HOLD"


def test_candlestick_hammer_buys_and_unknown_holds():
    hammer = IntradayCandle(START, 100.0, 100.5, 95.0, 100.3, 10)
    plain = IntradayCandle(START, 100.0, 102.0, 98.0, 101.5, 10)
    previous = IntradayCandle(START, 100.0, 101.0, 99.0, 100.0, 10)

    assert candlestick([previous, hammer]).signal == "BUY"
    assert candlestick([previous, plain]).signal == "HOLD"
    assert candlestick([plain]).signal == "HOLD"


def test_registry():
    assert set(list_strategies()) == {"ma_crossover", "breakout", "candlestick"}
    assert get_strategy(" MA_Crossover ").min_candles == 21

    with pytest.raises(ValueError, match="Unknown strategy"):
        get_strategy("magic")
