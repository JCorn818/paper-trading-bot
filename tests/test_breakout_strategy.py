
import pytest

from bot.breakout_strategy import (
    BreakoutSignal,
    generate_breakout_signal,
)


def test_detects_upward_breakout():
    result = generate_breakout_signal(
        previous_highs=[10, 11, 10.5, 11.5, 11],
        previous_lows=[9, 9.5, 9.2, 10, 9.8],
        current_close=12,
    )

    assert result.signal == "BUY"
    assert "exceeded recent high" in result.reason


def test_detects_downward_breakdown():
    result = generate_breakout_signal(
        previous_highs=[10, 11, 10.5, 11.5, 11],
        previous_lows=[9, 9.5, 9.2, 10, 9.8],
        current_close=8.5,
    )

    assert result.signal == "SELL"
    assert "fell below recent low" in result.reason


def test_returns_hold_inside_range():
    result = generate_breakout_signal(
        previous_highs=[10, 11, 10.5, 11.5, 11],
        previous_lows=[9, 9.5, 9.2, 10, 9.8],
        current_close=10.5,
    )

    assert result.signal == "HOLD"


def test_equal_to_resistance_is_not_breakout():
    result = generate_breakout_signal(
        previous_highs=[10, 11, 10.5, 11.5, 11],
        previous_lows=[9, 9.5, 9.2, 10, 9.8],
        current_close=11.5,
    )

    assert result.signal == "HOLD"


def test_equal_to_support_is_not_breakdown():
    result = generate_breakout_signal(
        previous_highs=[10, 11, 10.5, 11.5, 11],
        previous_lows=[9, 9.5, 9.2, 10, 9.8],
        current_close=9,
    )

    assert result.signal == "HOLD"


def test_insufficient_history_returns_hold():
    result = generate_breakout_signal(
        previous_highs=[10, 11],
        previous_lows=[9, 9.5],
        current_close=12,
    )

    assert result.signal == "HOLD"
    assert isinstance(result, BreakoutSignal)


def test_mismatched_history_lengths_are_rejected():
    with pytest.raises(ValueError):
        generate_breakout_signal(
            previous_highs=[10, 11],
            previous_lows=[9],
            current_close=12,
        )


def test_invalid_minimum_periods_are_rejected():
    with pytest.raises(ValueError):
        generate_breakout_signal(
            previous_highs=[10],
            previous_lows=[9],
            current_close=12,
            minimum_periods=0,
        )


@pytest.mark.parametrize("price", [0, -1, float("nan"), float("inf")])
def test_invalid_current_close_is_rejected(price):
    with pytest.raises(ValueError):
        generate_breakout_signal(
            previous_highs=[10, 11, 10.5, 11.5, 11],
            previous_lows=[9, 9.5, 9.2, 10, 9.8],
            current_close=price,
        )


def test_invalid_historical_prices_are_rejected():
    with pytest.raises(ValueError):
        generate_breakout_signal(
            previous_highs=[10, 11, 10.5, 11.5, float("nan")],
            previous_lows=[9, 9.5, 9.2, 10, 9.8],
            current_close=12,
        )


def test_low_cannot_exceed_high():
    with pytest.raises(ValueError):
        generate_breakout_signal(
            previous_highs=[10, 11, 10.5, 11.5, 11],
            previous_lows=[9, 9.5, 9.2, 12, 9.8],
            current_close=13,
        )
