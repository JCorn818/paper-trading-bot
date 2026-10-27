
from dataclasses import dataclass
from datetime import datetime

from bot.historical_data import get_historical_prices
from bot.intraday_data import get_intraday_candles
from bot.paper_simulator import PaperSimulator
from bot.strategy import generate_signal


@dataclass(frozen=True)
class CandleResult:
    """Result of processing one intraday candle."""

    timestamp: datetime
    price: float
    moving_average: float | None
    signal: str
    trade_executed: bool


class IntradayRunner:
    """Run a strategy against intraday data using paper trading only."""

    def __init__(
        self,
        simulator: PaperSimulator,
        moving_average_period: int = 20,
        shares: int = 1,
    ):
        if (
            not isinstance(moving_average_period, int)
            or isinstance(moving_average_period, bool)
            or moving_average_period < 2
        ):
            raise ValueError(
                "Moving-average period must be an integer of at least 2"
            )

        if (
            not isinstance(shares, int)
            or isinstance(shares, bool)
            or shares <= 0
        ):
            raise ValueError("Shares must be a positive integer")

        self.simulator = simulator
        self.moving_average_period = moving_average_period
        self.shares = shares
        self.latest_prices: dict[str, float] = {}
        self.results: list[CandleResult] = []
        self._last_timestamp: dict[str, datetime] = {}

    def process_candles(self, symbol: str, candles) -> list[CandleResult]:
        """Process candles in timestamp order, skipping duplicates."""

        cleaned_symbol = symbol.strip().upper()
        if not cleaned_symbol:
            raise ValueError("Stock symbol cannot be empty")

        ordered_candles = sorted(candles, key=lambda candle: candle.timestamp)
        new_results = []

        for candle in ordered_candles:
            timestamp = candle.timestamp

            previous_timestamp = self._last_timestamp.get(cleaned_symbol)
            if previous_timestamp is not None and timestamp <= previous_timestamp:
                continue

            price = float(candle.close)
            self.latest_prices[cleaned_symbol] = price

            previous_prices = [
                result.price
                for result in self.results
                if result.timestamp < timestamp
            ]

            # Use only earlier prices to avoid looking ahead.
            if len(previous_prices) < self.moving_average_period:
                signal = "HOLD"
                moving_average = None
            else:
                recent_prices = previous_prices[-self.moving_average_period:]
                moving_average = sum(recent_prices) / len(recent_prices)
                signal = generate_signal(price, moving_average)

            trade = self.simulator.process_candle(
                symbol=cleaned_symbol,
                timestamp=timestamp,
                price=price,
                signal=signal,
                shares=self.shares,
            )

            result = CandleResult(
                timestamp=timestamp,
                price=price,
                moving_average=moving_average,
                signal=signal,
                trade_executed=trade is not None,
            )

            self.results.append(result)
            new_results.append(result)
            self._last_timestamp[cleaned_symbol] = timestamp

        return new_results

    def portfolio_value(self) -> float:
        """Calculate portfolio value using the latest known prices."""

        return self.simulator.portfolio_value(self.latest_prices)


def fetch_and_process_intraday(
    runner: IntradayRunner,
    symbol: str,
    period: str = "1d",
    interval: str = "5m",
) -> list[CandleResult]:
    """Fetch intraday candles and pass them to the paper runner."""

    candles = get_intraday_candles(
        symbol=symbol,
        period=period,
        interval=interval,
    )

    return runner.process_candles(symbol, candles)
