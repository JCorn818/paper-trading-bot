class BacktestResult:
    def __init__(self, starting_cash: float, ending_cash: float, trades: int):
        self.starting_cash = starting_cash
        self.ending_cash = ending_cash
        self.trades = trades

    @property
    def profit_loss(self) -> float:
        return self.ending_cash - self.starting_cash