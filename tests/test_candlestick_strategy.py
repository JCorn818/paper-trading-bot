
import pytest

from bot.candlestick_strategy import (
    Candle,
    candlestick_signal,
    detect_candlestick_pattern,
)


def test_detects_bullish_engulfing():
    previous = Candle(10, 10.5, 7.5, 8)
    current = Candle(7.8, 10.5, 7.5, 10.2)

    assert detect_candlestick_pattern(previous, current) == (
        "BULLISH_ENGULFING"
    )


def test_detects_bearish_engulfing():
    previous = Candle(8, 10.5, 7.5, 10)
    current = Candle(10.2, 10.5, 7.5, 7.8)

    assert detect_candlestick_pattern(previous, current) == (
        "BEARISH_ENGULFING"
    )


def test_detects_doji():
    candle = Candle(10, 11, 9, 10.05)

    assert detect_candlestick_pattern(None, candle) == "DOJI"


def test_detects_hammer():
    candle = Candle(10.2, 10.5, 8, 10.4)

    assert detect_candlestick_pattern(None, candle) == "HAMMER"


def test_detects_shooting_star():
    candle = Candle(10.2, 12, 10.1, 10.4)

    assert detect_candlestick_pattern(None, candle) == "SHOOTING_STAR"


def test_returns_none_for_no_pattern():
    candle = Candle(10, 10.5, 9.5, 10.3)

    assert detect_candlestick_pattern(None, candle) is None


def test_invalid_candle_is_rejected():
    with pytest.raises(ValueError):
        Candle(open=10, high=9, low=8, close=9.5)


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        ("BULLISH_ENGULFING", "BUY"),
        ("HAMMER", "BUY"),
        ("BEARISH_ENGULFING", "SELL"),
        ("SHOOTING_STAR", "SELL"),
        ("DOJI", "HOLD"),
        (None, "HOLD"),
    ],
)
def test_candlestick_signal_mapping(pattern, expected):
    assert candlestick_signal(pattern) == expected
