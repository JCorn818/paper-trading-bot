
from unittest.mock import patch

import pandas as pd
import pytest

from bot.market_scanner import fetch_stock_history


@patch("bot.market_scanner.yf.Ticker")
def test_fetch_stock_history_returns_close_and_volume(mock_ticker):
    mock_ticker.return_value.history.return_value = pd.DataFrame({
        "Close": [100.0, 102.0, 105.0],
        "Volume": [1000, 1200, 1500],
    })

    result = fetch_stock_history("aapl", lookback_days=10)

    assert list(result.columns) == ["Close", "Volume"]
    assert result["Close"].tolist() == [100.0, 102.0, 105.0]
    mock_ticker.assert_called_once_with("AAPL")


@pytest.mark.parametrize("symbol", ["", "   "])
def test_fetch_stock_history_rejects_empty_symbol(symbol):
    with pytest.raises(ValueError, match="symbol cannot be empty"):
        fetch_stock_history(symbol)


@pytest.mark.parametrize("days", [0, 1, -1, True, 2.5])
def test_fetch_stock_history_rejects_invalid_lookback(days):
    with pytest.raises(ValueError, match="lookback_days"):
        fetch_stock_history("AAPL", lookback_days=days)


@patch("bot.market_scanner.yf.Ticker")
def test_fetch_stock_history_rejects_missing_volume(mock_ticker):
    mock_ticker.return_value.history.return_value = pd.DataFrame({
        "Close": [100.0, 102.0],
    })

    with pytest.raises(ValueError, match="No usable"):
        fetch_stock_history("AAPL")


@patch("bot.market_scanner.yf.Ticker")
def test_fetch_stock_history_rejects_insufficient_data(mock_ticker):
    mock_ticker.return_value.history.return_value = pd.DataFrame({
        "Close": [100.0],
        "Volume": [1000],
    })

    with pytest.raises(ValueError, match="Insufficient"):
        fetch_stock_history("AAPL")
