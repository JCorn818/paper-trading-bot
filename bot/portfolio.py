class Portfolio:
    def __init__(self, cash: float = 10000.0):
        self.cash = cash
        self.positions = {}

    def add_position(self, symbol: str, shares: int, price: float) -> None:
        cost = shares * price

        if cost > self.cash:
            raise ValueError("Not enough cash")

        self.cash -= cost
        self.positions[symbol] = self.positions.get(symbol, 0) + shares

    def remove_position(self, symbol: str, shares: int, price: float) -> None:
        current_shares = self.positions.get(symbol, 0)

        if shares > current_shares:
            raise ValueError("Not enough shares")

        self.cash += shares * price
        self.positions[symbol] = current_shares - shares

    def total_value(self, prices: dict[str, float]) -> float:
        value = self.cash

        for symbol, shares in self.positions.items():
            value += shares * prices.get(symbol, 0)

        return value