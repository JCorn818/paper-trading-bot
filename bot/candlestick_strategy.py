
from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class Candle:
    """Represents one OHLC candlestick."""

    open: float
    high: float
    low: float
    close: float

    def __post_init__(self) -> None:
        values = (self.open, self.high, self.low, self.close)

        if not all(isfinite(value) for value in values):
            raise ValueError("Candle prices must be finite numbers")

        if self.low > self.high:
            raise ValueError("Candle low cannot exceed its high")

        if self.low > min(self.open, self.close):
            raise ValueError("Candle low cannot exceed its open or close")

        if self.high < max(self.open, self.close):
            raise ValueError("Candle high cannot be below its open or close")


def detect_candlestick_pattern(
    previous: Candle | None,
    current: Candle,
) -> str | None:
    """Detect basic candlestick patterns."""

    body = abs(current.close - current.open)
    candle_range = current.high - current.low

    if candle_range <= 0:
        return None

    upper_wick = current.high - max(current.open, current.close)
    lower_wick = min(current.open, current.close) - current.low

    if previous is not None:
        # Bullish engulfing pattern.
        if (
            previous.close < previous.open
            and current.close > current.open
            and current.open <= previous.close
            and current.close >= previous.open
        ):
            return "BULLISH_ENGULFING"

        # Bearish engulfing pattern.
        if (
            previous.close > previous.open
            and current.close < current.open
            and current.open >= previous.close
            and current.close <= previous.open
        ):
            return "BEARISH_ENGULFING"

    # Hammer: small body and long lower wick.
    if (
        lower_wick >= body * 2
        and upper_wick <= body
        and body <= candle_range * 0.35
    ):
        return "HAMMER"

    # Shooting star: small body and long upper wick.
    if (
        upper_wick >= body * 2
        and lower_wick <= body
        and body <= candle_range * 0.35
    ):
        return "SHOOTING_STAR"

    # Doji: open and close are very close.
    if body <= candle_range * 0.10:
        return "DOJI"

    return None


def candlestick_signal(pattern: str | None) -> str:
    """Map a detected pattern to a preliminary research signal."""

    if pattern in ("BULLISH_ENGULFING", "HAMMER"):
        return "BUY"

    if pattern in ("BEARISH_ENGULFING", "SHOOTING_STAR"):
        return "SELL"

    return "HOLD"
