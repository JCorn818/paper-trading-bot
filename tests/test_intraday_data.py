
import pandas as pd
import pytest

from bot.intraday_data import (
    IntradayCandle,
    get_intraday_candles,
)


class FakeTicker:
    """Mock Yahoo Finance so tests do not need internet access."""

    def __init__(self, history):
        self._history = history
        self.requested_symbol = None

    def history(self, **kwargs):
        return self._history


def make_history():
    """Create predictable sample intraday market data."""

    index = pd.date_range(
        "2026-10-26 09:30",
        periods=2,
        freq="5min",
        tz="America/New_York",
    )

    return pd.DataFrame(
        {
            "Open": [100.0, 101.0],
            "High": [102.0, 103.0],
            "Low": [99.0, 100.0],
            "Close": [101.0, 102.0],
            "Volume": [1000, 1200],
        },
        index=index,
    )


def install_fake_ticker(monkeypatch, history):
    """Replace the real Yahoo Finance connection with test data."""

    from bot import intraday_data

    monkeypatch.setattr(
        intraday_data.yf,
        "Ticker",
        lambda symbol: FakeTicker(history),
    )


def test_fetches_and_converts_intraday_candles(monkeypatch):
    install_fake_ticker(monkeypatch, make_history())

    candles = get_intraday_candles(" aapl ")

    assert len(candles) == 2
    assert all(isinstance(candle, IntradayCandle) for candle in candles)

    assert candles[0].open == 100.0
    assert candles[0].high == 102.0
    assert candles[0].low == 99.0
    assert candles[0].close == 101.0
    assert candles[0].volume == 1000

    assert candles[0].timestamp.tzinfo is not None
    assert candles[1].timestamp > candles[0].timestamp


def test_empty_symbol_is_rejected():
    with pytest.raises(ValueError, match="cannot be empty"):
        get_intraday_candles("   ")


def test_unsupported_interval_is_rejected():
    with pytest.raises(ValueError, match="Unsupported intraday interval"):
        get_intraday_candles("AAPL", interval="3m")


def test_empty_period_is_rejected():
    with pytest.raises(ValueError, match="Period cannot be empty"):
        get_intraday_candles("AAPL", period="   ")


def test_empty_yahoo_response_is_rejected(monkeypatch):
    install_fake_ticker(monkeypatch, pd.DataFrame())

    with pytest.raises(ValueError, match="No intraday data found"):
        get_intraday_candles("AAPL")


def test_missing_required_columns_are_rejected(monkeypatch):
    index = pd.date_range("2026-10-26", periods=1, freq="5min")
    history = pd.DataFrame(
        {"Close": [100.0]},
        index=index,
    )
    install_fake_ticker(monkeypatch, history)

    with pytest.raises(ValueError, match="missing required columns"):
        get_intraday_candles("AAPL")


def test_invalid_candles_are_skipped(monkeypatch):
    index = pd.date_range("2026-10-26", periods=3, freq="5min")

    history = pd.DataFrame(
        {
            "Open": [100.0, 100.0, float("nan")],
            "High": [102.0, 99.0, 102.0],
            "Low": [99.0, 101.0, 99.0],
            "Close": [101.0, 100.0, 101.0],
            "Volume": [1000, 1000, 1000],
        },
        index=index,
    )
    install_fake_ticker(monkeypatch, history)

    candles = get_intraday_candles("AAPL")

    assert len(candles) == 1
    assert candles[0].close == 101.0


def test_no_valid_candles_are_rejected(monkeypatch):
    index = pd.date_range("2026-10-26", periods=1, freq="5min")

    history = pd.DataFrame(
        {
            "Open": [100.0],
            "High": [99.0],
            "Low": [101.0],
            "Close": [100.0],
            "Volume": [1000],
        },
        index=index,
    )
    install_fake_ticker(monkeypatch, history)

    with pytest.raises(ValueError, match="No valid intraday candles"):
        get_intraday_candles("AAPL")
