def generate_signal(price: float, moving_average: float) -> str:
    """Return a basic trading signal."""

    if price > moving_average:
        return "BUY"

    if price < moving_average:
        return "SELL"

    return "HOLD"