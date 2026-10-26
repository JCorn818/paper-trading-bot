
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class BreakoutSignal:
    """Describes a breakout research signal."""

    signal: str
    reason: str


def generate_breakout_signal(
    previous_highs: list[float],
    previous_lows: list[float],
    current_close: float,
    minimum_periods: int = 5,
) -> BreakoutSignal:
    """
    Detect a breakout above recent highs or below recent lows.

    The input lists must contain historical candles only.
    The current candle must not be included in either list.
    """

    if minimum_periods < 1:
        raise ValueError("minimum_periods must be at least 1")

    if len(previous_highs) != len(previous_lows):
        raise ValueError(
            "previous_highs and previous_lows must have equal lengths"
        )

    if not isfinite(current_close) or current_close <= 0:
        raise ValueError("current_close must be a finite positive number")

    if len(previous_highs) < minimum_periods:
        return BreakoutSignal(
            signal="HOLD",
            reason="Not enough historical candles to evaluate a breakout.",
        )

    for high, low in zip(previous_highs, previous_lows):
        if not isfinite(high) or not isfinite(low):
            raise ValueError("Historical prices must be finite numbers")

        if high <= 0 or low <= 0:
            raise ValueError("Historical prices must be positive")

        if low > high:
            raise ValueError("A historical low cannot exceed its high")

    resistance = max(previous_highs)
    support = min(previous_lows)

    if current_close > resistance:
        return BreakoutSignal(
            signal="BUY",
            reason=(
                f"Close {current_close} exceeded recent high "
                f"{resistance}."
            ),
        )

    if current_close < support:
        return BreakoutSignal(
            signal="SELL",
            reason=(
                f"Close {current_close} fell below recent low "
                f"{support}."
            ),
        )

    return BreakoutSignal(
        signal="HOLD",
        reason="Close remained within the recent trading range.",
    )
