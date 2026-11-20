"""Rank stock candidates using historical price and volume data."""

from dataclasses import dataclass
from collections.abc import Callable, Iterable
import pandas as pd
from datetime import date, timedelta

import yfinance as yf

from config.universes import get_universe

@dataclass(frozen=True)
class ScanResult:
    symbol: str
    score: float
    latest_price: float
    change_percent: float
    average_volume: float
@dataclass(frozen=True)
class ScanFailure:
    symbol: str
    reason: str


@dataclass(frozen=True)
class ScanReport:
    results: list[ScanResult]
    failures: list[ScanFailure]
    symbols_received: int
    symbols_scanned: int

    @property
    def symbols_skipped(self) -> int:
        return len(self.failures)

def score_stock(symbol: str, history: pd.DataFrame) -> ScanResult | None:
    """Score a stock using recent momentum and average trading volume.

    Returns None when the input data is insufficient or invalid.
    Expected columns: Close and Volume.
    """
    cleaned_symbol = symbol.strip().upper()
    if not cleaned_symbol:
        raise ValueError("Stock symbol cannot be empty")

    if not isinstance(history, pd.DataFrame):
        raise TypeError("history must be a pandas DataFrame")

    if not {"Close", "Volume"}.issubset(history.columns):
        return None

    data = history[["Close", "Volume"]].copy()
    data["Close"] = pd.to_numeric(data["Close"], errors="coerce")
    data["Volume"] = pd.to_numeric(data["Volume"], errors="coerce")
    data = data.dropna()

    if len(data) < 2:
        return None

    if (
        (data["Close"] <= 0).any()
        or (data["Volume"] < 0).any()
    ):
        return None

    first_close = float(data["Close"].iloc[0])
    latest_price = float(data["Close"].iloc[-1])

    change_percent = (latest_price / first_close - 1) * 100
    average_volume = float(data["Volume"].mean())

    # Initial transparent ranking rule: recent percentage momentum.
    # Volume is reported for inspection, not yet used as a score multiplier.
    score = change_percent

    return ScanResult(
        symbol=cleaned_symbol,
        score=score,
        latest_price=latest_price,
        change_percent=change_percent,
        average_volume=average_volume,
    )


def rank_stocks(
    histories: dict[str, pd.DataFrame],
) -> list[ScanResult]:
    """Rank valid stocks from highest to lowest momentum score."""
    results = []

    for symbol, history in histories.items():
        result = score_stock(symbol, history)
        if result is not None:
            results.append(result)

    return sorted(results, key=lambda item: item.score, reverse=True)


def fetch_stock_history(
    symbol: str,
    lookback_days: int = 30,
) -> pd.DataFrame:
    """Fetch daily closing prices and volume for scanner analysis."""
    cleaned_symbol = symbol.strip().upper()

    if not cleaned_symbol:
        raise ValueError("Stock symbol cannot be empty")

    if (
        not isinstance(lookback_days, int)
        or isinstance(lookback_days, bool)
        or lookback_days < 2
    ):
        raise ValueError("lookback_days must be an integer of at least 2")

    end_date = date.today() + timedelta(days=1)
    start_date = end_date - timedelta(days=lookback_days)

    history = yf.Ticker(cleaned_symbol).history(
        start=start_date.isoformat(),
        end=end_date.isoformat(),
        interval="1d",
        auto_adjust=True,
        actions=False,
    )

    if history.empty or not {"Close", "Volume"}.issubset(history.columns):
        raise ValueError(
            f"No usable price and volume data found for {cleaned_symbol}"
        )

    data = history[["Close", "Volume"]].copy()
    data["Close"] = pd.to_numeric(data["Close"], errors="coerce")
    data["Volume"] = pd.to_numeric(data["Volume"], errors="coerce")
    data = data.dropna()

    if len(data) < 2:
        raise ValueError(
            f"Insufficient valid historical data for {cleaned_symbol}"
        )

    if (data["Close"] <= 0).any() or (data["Volume"] < 0).any():
        raise ValueError(f"Invalid price or volume data for {cleaned_symbol}")

    return data


def scan_stocks(
    symbols: Iterable[str],
    history_fetcher: Callable[[str], pd.DataFrame] | None = None,
) -> list[ScanResult]:
    """Fetch and rank multiple stocks, skipping individual data failures.

    The optional history_fetcher makes the scanner easy to test without
    making live Yahoo Finance requests.
    """
    if history_fetcher is None:
        history_fetcher = fetch_stock_history

    results: list[ScanResult] = []
    seen_symbols: set[str] = set()

    for symbol in symbols:
        if not isinstance(symbol, str) or not symbol.strip():
            continue

        cleaned_symbol = symbol.strip().upper()

        if cleaned_symbol in seen_symbols:
            continue

        seen_symbols.add(cleaned_symbol)

        try:
            history = history_fetcher(cleaned_symbol)
            result = score_stock(cleaned_symbol, history)
        except Exception:
            # One unavailable symbol should not stop the entire scan.
            continue

        if result is not None:
            results.append(result)

    return sorted(results, key=lambda item: item.score, reverse=True)
def scan_stocks_detailed(
    symbols: Iterable[str],
    history_fetcher: Callable[[str], pd.DataFrame] | None = None,
) -> ScanReport:
    """Scan symbols and report successful results and failures."""
    if history_fetcher is None:
        history_fetcher = fetch_stock_history

    results: list[ScanResult] = []
    failures: list[ScanFailure] = []
    seen_symbols: set[str] = set()
    symbols_received = 0

    for symbol in symbols:
        symbols_received += 1

        if not isinstance(symbol, str) or not symbol.strip():
            failures.append(
                ScanFailure(str(symbol), "Invalid or empty symbol")
            )
            continue

        cleaned_symbol = symbol.strip().upper()

        if cleaned_symbol in seen_symbols:
            failures.append(
                ScanFailure(cleaned_symbol, "Duplicate symbol")
            )
            continue

        seen_symbols.add(cleaned_symbol)

        try:
            history = history_fetcher(cleaned_symbol)
            result = score_stock(cleaned_symbol, history)
        except Exception as exc:
            failures.append(
                ScanFailure(
                    cleaned_symbol,
                    str(exc) or type(exc).__name__,
                )
            )
            continue

        if result is None:
            failures.append(
                ScanFailure(
                    cleaned_symbol,
                    "Insufficient or invalid price/volume data",
                )
            )
            continue

        results.append(result)

    results.sort(key=lambda item: item.score, reverse=True)

    return ScanReport(
        results=results,
        failures=failures,
        symbols_received=symbols_received,
        symbols_scanned=len(results),
    )


def scan_universe(
    universe_name: str,
    history_fetcher: Callable[[str], pd.DataFrame] | None = None,
) -> ScanReport:
    """Scan every symbol in a named universe from config/universes.py.

    Raises ValueError if the universe name is unknown.
    """
    return scan_stocks_detailed(
        get_universe(universe_name),
        history_fetcher=history_fetcher,
    )
