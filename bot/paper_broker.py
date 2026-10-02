class PaperBroker:
    def __init__(self, starting_cash: float = 10000.0):
        self.cash = starting_cash
        self.positions = {}

    def buy(self, symbol: str, shares: int, price: float) -> None:
        cost = shares * price

        if cost > self.cash:
            raise ValueError("Not enough cash")

        self.cash -= cost
        self.positions[symbol] = self.positions.get(symbol, 0) + shares

    def sell(self, symbol: str, shares: int, price: float) -> None:
        current_shares = self.positions.get(symbol, 0)

        if shares > current_shares:
            raise ValueError("Not enough shares")

        self.cash += shares * price
        self.positions[symbol] = current_shares - shares