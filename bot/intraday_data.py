
from dataclasses import dataclass
from datetime import datetime
import math

import yfinance as yf


@dataclass(frozen=True)
class IntradayCandle:
    """One intraday market-data candle."""

    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: int | None = None


SUPPORTED_INTERVALS = {
    "1m",
    "2m",
    "5m",
    "15m",
    "30m",
    "60m",
    "90m",
    "1h",
}


def get_intraday_candles(
    symbol: str,
    period: str = "1d",
    interval: str = "5m",
) -> list[IntradayCandle]:
    """Fetch and validate intraday candles using Yahoo Finance."""

    cleaned_symbol = symbol.strip().upper()

    if not cleaned_symbol:
        raise ValueError("Stock symbol cannot be empty")

    if interval not in SUPPORTED_INTERVALS:
        raise ValueError(
            f"Unsupported intraday interval: {interval}"
        )

    if not period.strip():
        raise ValueError("Period cannot be empty")

    history = yf.Ticker(cleaned_symbol).history(
        period=period,
        interval=interval,
        auto_adjust=True,
        actions=False,
    )

    if history.empty:
        raise ValueError(
            f"No intraday data found for {cleaned_symbol}"
        )

    required_columns = {"Open", "High", "Low", "Close"}
    missing_columns = required_columns - set(history.columns)

    if missing_columns:
        missing = ", ".join(sorted(missing_columns))
        raise ValueError(
            f"Intraday data is missing required columns: {missing}"
        )

    candles = []

    for timestamp, row in history.iterrows():
        try:
            open_price = float(row["Open"])
            high = float(row["High"])
            low = float(row["Low"])
            close = float(row["Close"])
        except (TypeError, ValueError):
            continue

        prices = (open_price, high, low, close)

        if not all(
            math.isfinite(price) and price > 0
            for price in prices
        ):
            continue

        if (
            high < low
            or high < max(open_price, close)
            or low > min(open_price, close)
        ):
            continue

        volume = None

        if "Volume" in history.columns:
            try:
                raw_volume = float(row["Volume"])

                if math.isfinite(raw_volume) and raw_volume >= 0:
                    volume = int(raw_volume)
            except (TypeError, ValueError):
                pass

        candles.append(
            IntradayCandle(
                timestamp=timestamp.to_pydatetime(),
                open=open_price,
                high=high,
                low=low,
                close=close,
                volume=volume,
            )
        )

    if not candles:
        raise ValueError(
            f"No valid intraday candles found for {cleaned_symbol}"
        )

    return candles
