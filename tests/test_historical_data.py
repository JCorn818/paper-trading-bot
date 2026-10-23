
from datetime import date
from unittest.mock import patch

import pandas as pd
import pytest

from bot.historical_data import get_historical_prices


@patch("bot.historical_data.yf.Ticker")
def test_get_historical_prices_returns_closing_prices(mock_ticker):
    mock_ticker.return_value.history.return_value = pd.DataFrame(
        {"Close": [100.0, 102.5, 101.0]}
    )

    prices = get_historical_prices(
        "aapl",
        date(2025, 1, 1),
        date(2025, 1, 5),
    )

    assert prices == [100.0, 102.5, 101.0]
    mock_ticker.assert_called_once_with("AAPL")


def test_get_historical_prices_rejects_empty_symbol():
    with pytest.raises(ValueError, match="symbol cannot be empty"):
        get_historical_prices(
            " ",
            date(2025, 1, 1),
            date(2025, 1, 5),
        )


def test_get_historical_prices_rejects_invalid_date_range():
    with pytest.raises(ValueError, match="Start date must be before end date"):
        get_historical_prices(
            "AAPL",
            date(2025, 1, 5),
            date(2025, 1, 1),
        )


@patch("bot.historical_data.yf.Ticker")
def test_get_historical_prices_handles_no_data(mock_ticker):
    mock_ticker.return_value.history.return_value = pd.DataFrame()

    with pytest.raises(ValueError, match="No historical prices found"):
        get_historical_prices(
            "AAPL",
            date(2025, 1, 1),
            date(2025, 1, 5),
        )


@patch("bot.historical_data.yf.Ticker")
def test_get_historical_prices_rejects_nonpositive_prices(mock_ticker):
    mock_ticker.return_value.history.return_value = pd.DataFrame(
        {"Close": [100.0, 0.0]}
    )

    with pytest.raises(ValueError, match="invalid price"):
        get_historical_prices(
            "AAPL",
            date(2025, 1, 1),
            date(2025, 1, 5),
        )
