class MarketData:
    def __init__(self, prices: dict[str, float] | None = None):
        self.prices = prices or {}

    def set_price(self, symbol: str, price: float) -> None:
        if price <= 0:
            raise ValueError("Price must be positive")

        self.prices[symbol] = price

    def get_price(self, symbol: str) -> float:
        if symbol not in self.prices:
            raise ValueError(f"No price available for {symbol}")

        return self.prices[symbol]