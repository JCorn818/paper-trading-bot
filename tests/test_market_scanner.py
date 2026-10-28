
import pandas as pd
import pytest

from bot.market_scanner import rank_stocks, score_stock
from datetime import date, timedelta

import yfinance as yf

def make_history(closes, volumes=None):
    if volumes is None:
        volumes = [1000] * len(closes)

    return pd.DataFrame({
        "Close": closes,
        "Volume": volumes,
    })


def test_score_stock_calculates_momentum():
    result = score_stock("aapl", make_history([100, 110]))

    assert result is not None
    assert result.symbol == "AAPL"
    assert result.latest_price == 110
    assert result.change_percent == pytest.approx(10)
    assert result.score == pytest.approx(10)


def test_rank_stocks_orders_highest_momentum_first():
    ranked = rank_stocks({
        "AAA": make_history([100, 105]),
        "BBB": make_history([100, 120]),
        "CCC": make_history([100, 102]),
    })

    assert [item.symbol for item in ranked] == ["BBB", "AAA", "CCC"]


def test_score_stock_rejects_insufficient_history():
    assert score_stock("AAA", make_history([100])) is None


def test_score_stock_rejects_invalid_prices():
    assert score_stock("AAA", make_history([100, 0])) is None


def test_rank_stocks_skips_missing_columns():
    invalid = pd.DataFrame({"Open": [10, 11]})

    ranked = rank_stocks({"AAA": invalid})

    assert ranked == []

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
        raise ValueError(f"No usable price and volume data found for {cleaned_symbol}")

    data = history[["Close", "Volume"]].copy()
    data["Close"] = pd.to_numeric(data["Close"], errors="coerce")
    data["Volume"] = pd.to_numeric(data["Volume"], errors="coerce")
    data = data.dropna()

    if len(data) < 2:
        raise ValueError(f"Insufficient valid historical data for {cleaned_symbol}")

    if (
        not data["Close"].map(lambda value: pd.notna(value) and value > 0).all()
        or not data["Volume"].map(lambda value: pd.notna(value) and value >= 0).all()
    ):
        raise ValueError(f"Invalid price or volume data for {cleaned_symbol}")

    return data
