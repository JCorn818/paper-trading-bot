"""Fetch candles and keep only the ones that are finished.

The existing intraday runner can trade on the newest candle while it is still
forming. Strategies in the auto-trader use drop_incomplete() so a signal is
never based on a price that is still changing.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, time, timedelta, timezone
import math
import time as time_module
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


# ----------------------------------------------------------------------
# Fetching many symbols at once (needed to scan the whole market)
# ----------------------------------------------------------------------


def _download_frame(tickers: list[str], period: str, interval: str):
    import yfinance as yf  # imported here so tests never need the network

    return yf.download(
        tickers=tickers,
        period=period,
        interval=interval,
        group_by="ticker",
        auto_adjust=True,
        progress=False,
        threads=True,
    )


def _frames_by_symbol(frame, symbols: Sequence[str]) -> dict:
    """Split a yfinance multi-ticker download into one frame per symbol."""
    import pandas as pd

    if frame is None or frame.empty:
        return {}

    if not isinstance(frame.columns, pd.MultiIndex):
        # A single-ticker download can come back without the ticker level.
        if len(symbols) == 1:
            return {symbols[0]: frame.dropna(how="all")}

        return {}

    if "Close" in set(frame.columns.get_level_values(0)):
        frame = frame.swaplevel(0, 1, axis=1)  # make the ticker the top level

    found = {}
    available = set(frame.columns.get_level_values(0))

    for symbol in symbols:
        if symbol in available:
            part = frame[symbol].dropna(how="all")

            if not part.empty:
                found[symbol] = part

    return found


def get_candles_batch(
    symbols: Sequence[str],
    period: str = "2mo",
    interval: str = "1d",
    downloader: Callable | None = None,
) -> dict[str, list[IntradayCandle]]:
    """Fetch candles for many symbols in one request.

    Symbols with no usable data are simply left out of the result.
    """
    cleaned = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))

    if not cleaned:
        return {}

    frame = (downloader or _download_frame)(cleaned, period, interval)
    candles: dict[str, list[IntradayCandle]] = {}

    for symbol, part in _frames_by_symbol(frame, cleaned).items():
        try:
            candles[symbol] = _frame_to_candles(part)
        except ValueError:
            continue

    return candles


class BatchCandleSource:
    """A candle fetcher that downloads many symbols per request.

    Call prefetch() with every symbol you will need, then use the object as a
    normal fetcher (symbol, period, interval). Falls back to one-at-a-time
    fetching for anything not prefetched.
    """

    def __init__(
        self,
        downloader: Callable | None = None,
        chunk_size: int = 100,
        ttl_seconds: float = 45.0,
        clock: Callable[[], float] = time_module.monotonic,
        single_fetcher: Callable = get_candles,
    ):
        self.downloader = downloader
        self.chunk_size = max(chunk_size, 1)
        self.ttl_seconds = ttl_seconds
        self.clock = clock
        self.single_fetcher = single_fetcher
        self._cache: dict[tuple[str, str, str], tuple[float, list]] = {}
        self._missing: dict[tuple[str, str, str], float] = {}

    def prefetch(self, symbols: Sequence[str], period: str, interval: str) -> None:
        cleaned = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
        now = self.clock()

        for start in range(0, len(cleaned), self.chunk_size):
            chunk = cleaned[start:start + self.chunk_size]

            try:
                result = get_candles_batch(chunk, period, interval, self.downloader)
            except Exception:
                continue  # these symbols will fall back to single fetches

            for symbol in chunk:
                key = (symbol, period, interval)

                if symbol in result:
                    self._cache[key] = (now, result[symbol])
                    self._missing.pop(key, None)
                else:
                    self._missing[key] = now

    def __call__(self, symbol: str, period: str, interval: str) -> list[IntradayCandle]:
        key = (symbol.strip().upper(), period, interval)
        now = self.clock()
        cached = self._cache.get(key)

        if cached and now - cached[0] <= self.ttl_seconds:
            return cached[1]

        missing_at = self._missing.get(key)

        if missing_at is not None and now - missing_at <= self.ttl_seconds:
            raise ValueError(f"{key[0]}: no data returned by the batch download")

        return self.single_fetcher(key[0], period, interval)
