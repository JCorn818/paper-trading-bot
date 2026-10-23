from datetime import date

import yfinance as yf


def get_historical_prices(
    symbol: str,
    start_date: date,
    end_date: date,
) -> list[float]:
    """Fetch daily closing prices for a stock over a date range."""

    cleaned_symbol = symbol.strip().upper()

    if not cleaned_symbol:
        raise ValueError("Stock symbol cannot be empty")

    if start_date >= end_date:
        raise ValueError("Start date must be before end date")

    history = yf.Ticker(cleaned_symbol).history(
        start=start_date.isoformat(),
        end=end_date.isoformat(),
        interval="1d",
        auto_adjust=True,
    )

    if history.empty or "Close" not in history.columns:
        raise ValueError(
            f"No historical prices found for {cleaned_symbol} "
            "in the selected date range"
        )

    closing_prices = history["Close"].dropna().tolist()

    prices = [float(price) for price in closing_prices]

    if not prices:
        raise ValueError(
            f"No valid closing prices found for {cleaned_symbol}"
        )

    if any(price <= 0 for price in prices):
        raise ValueError("Historical data contains an invalid price")

    return prices
