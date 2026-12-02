"""Strategies that read a list of COMPLETED candles and return a signal.

Each strategy only looks at candles that are already finished, so a signal
never depends on a price that is still changing.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from bot.breakout_strategy import generate_breakout_signal
from bot.candlestick_strategy import (
    Candle,
    candlestick_signal,
    detect_candlestick_pattern,
)


@dataclass(frozen=True)
class StrategyDecision:
    signal: str  # BUY, SELL, or HOLD
    reason: str


@dataclass(frozen=True)
class StrategySpec:
    name: str
    label: str
    description: str
    min_candles: int
    func: Callable[[Sequence], StrategyDecision]


def _average(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def moving_average_crossover(
    candles: Sequence,
    fast: int = 10,
    slow: int = 20,
) -> StrategyDecision:
    """BUY when the fast average crosses above the slow one; SELL on the reverse.

    Unlike "price above the average", this only fires on the candle where
    the cross happens, so it does not buy again on every later candle.
    """
    if fast < 1 or slow <= fast:
        raise ValueError("Need 1 <= fast < slow")

    if len(candles) < slow + 1:
        return StrategyDecision("HOLD", f"Needs {slow + 1} candles")

    closes = [float(candle.close) for candle in candles]

    fast_now = _average(closes[-fast:])
    slow_now = _average(closes[-slow:])
    fast_before = _average(closes[-fast - 1:-1])
    slow_before = _average(closes[-slow - 1:-1])

    if fast_before <= slow_before and fast_now > slow_now:
        return StrategyDecision(
            "BUY",
            f"{fast}-candle average crossed above {slow}-candle average",
        )

    if fast_before >= slow_before and fast_now < slow_now:
        return StrategyDecision(
            "SELL",
            f"{fast}-candle average crossed below {slow}-candle average",
        )

    return StrategyDecision("HOLD", "No moving-average crossover")


def breakout(candles: Sequence, lookback: int = 20) -> StrategyDecision:
    """BUY on a close above the recent high; SELL on a close below the low."""
    if len(candles) < lookback + 1:
        return StrategyDecision("HOLD", f"Needs {lookback + 1} candles")

    history = candles[-lookback - 1:-1]
    current = candles[-1]

    result = generate_breakout_signal(
        previous_highs=[float(c.high) for c in history],
        previous_lows=[float(c.low) for c in history],
        current_close=float(current.close),
        minimum_periods=lookback,
    )
    return StrategyDecision(result.signal, result.reason)


def candlestick(candles: Sequence) -> StrategyDecision:
    """Signal from the latest candlestick pattern (a weak, short-term signal)."""
    if len(candles) < 2:
        return StrategyDecision("HOLD", "Needs 2 candles")

    try:
        previous = Candle(
            candles[-2].open, candles[-2].high, candles[-2].low, candles[-2].close
        )
        current = Candle(
            candles[-1].open, candles[-1].high, candles[-1].low, candles[-1].close
        )
    except ValueError as exc:
        return StrategyDecision("HOLD", f"Skipped inconsistent candle: {exc}")

    pattern = detect_candlestick_pattern(previous, current)
    signal = candlestick_signal(pattern)

    if pattern is None:
        return StrategyDecision("HOLD", "No candlestick pattern")

    return StrategyDecision(signal, f"Pattern: {pattern.replace('_', ' ').title()}")


STRATEGIES: dict[str, StrategySpec] = {
    "ma_crossover": StrategySpec(
        name="ma_crossover",
        label="Moving-average crossover (10/20)",
        description="Buys when the 10-candle average crosses above the 20-candle average.",
        min_candles=21,
        func=moving_average_crossover,
    ),
    "breakout": StrategySpec(
        name="breakout",
        label="20-candle breakout",
        description="Buys a close above the prior 20-candle high; sells below the low.",
        min_candles=21,
        func=breakout,
    ),
    "candlestick": StrategySpec(
        name="candlestick",
        label="Candlestick patterns",
        description="Hammer / engulfing patterns. A weak signal on its own.",
        min_candles=2,
        func=candlestick,
    ),
}


def list_strategies() -> list[str]:
    return list(STRATEGIES)


def get_strategy(name: str) -> StrategySpec:
    key = name.strip().lower() if isinstance(name, str) else ""

    if key not in STRATEGIES:
        available = ", ".join(STRATEGIES)
        raise ValueError(f"Unknown strategy: {name!r}. Available: {available}")

    return STRATEGIES[key]
