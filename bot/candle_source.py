"""Fetch candles and keep only the ones that are finished.

The existing intraday runner can trade on the newest candle while it is still
forming. Strategies in the auto-trader use drop_incomplete() so a signal is
never based on a price that is still changing.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
import math
from zoneinfo import ZoneInfo

from bot.intraday_data import IntradayCandle, get_intraday_candles

MARKET_TZ = ZoneInfo("America/New_York")
MARKET_CLOSE = time(16, 0)

INTERVAL_MINUTES = {
    "1m": 1,
    "2m": 2,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "60m": 60,
    "90m": 90,
    "1h": 60,
}

SUPPORTED_AUTO_INTERVALS = ["1d", "60m", "30m", "15m", "5m"]


def is_candle_complete(
    timestamp: datetime,
    interval: str,
    now: datetime | None = None,
) -> bool:
    """True once a candle's time window has fully passed."""
    moment = now or datetime.now(timezone.utc)

    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)

    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=MARKET_TZ)

    if interval == "1d":
        day = timestamp.astimezone(MARKET_TZ).date()
        close = datetime.combine(day, MARKET_CLOSE, tzinfo=MARKET_TZ)
        return moment >= close

    if interval not in INTERVAL_MINUTES:
        raise ValueError(f"Unsupported interval: {interval}")

    return moment >= timestamp + timedelta(minutes=INTERVAL_MINUTES[interval])


def drop_incomplete(
    candles: list[IntradayCandle],
    interval: str,
    now: datetime | None = None,
) -> list[IntradayCandle]:
    """Return the candles that are finished, oldest first."""
    ordered = sorted(candles, key=lambda candle: candle.timestamp)
    return [c for c in ordered if is_candle_complete(c.timestamp, interval, now)]


def _frame_to_candles(history) -> list[IntradayCandle]:
    required = {"Open", "High", "Low", "Close"}

    if history is None or history.empty:
        raise ValueError("No candle data returned")

    missing = required - set(history.columns)

    if missing:
        raise ValueError(f"Candle data is missing columns: {', '.join(sorted(missing))}")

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

        if not all(math.isfinite(p) and p > 0 for p in prices):
            continue

        if high < low or high < max(open_price, close) or low > min(open_price, close):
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
        raise ValueError("No valid candles found")

    return candles


def get_candles(
    symbol: str,
    period: str = "1y",
    interval: str = "1d",
) -> list[IntradayCandle]:
    """Fetch candles from Yahoo Finance; supports daily and intraday intervals."""
    cleaned = symbol.strip().upper()

    if not cleaned:
        raise ValueError("Stock symbol cannot be empty")

    if interval != "1d":
        return get_intraday_candles(cleaned, period=period, interval=interval)

    import yfinance as yf  # imported here so tests never need the network

    history = yf.Ticker(cleaned).history(
        period=period,
        interval="1d",
        auto_adjust=True,
        actions=False,
    )

    try:
        return _frame_to_candles(history)
    except ValueError as exc:
        raise ValueError(f"{cleaned}: {exc}") from exc
