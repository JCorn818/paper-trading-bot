class BacktestResult:
    def __init__(
        self,
        starting_cash: float,
        ending_cash: float,
        trades: int,
        starting_positions_value: float = 0.0,
        ending_positions_value: float = 0.0,
    ):
        self.starting_cash = starting_cash
        self.ending_cash = ending_cash
        self.trades = trades
        self.starting_positions_value = starting_positions_value
        self.ending_positions_value = ending_positions_value

    @property
    def starting_value(self) -> float:
        return self.starting_cash + self.starting_positions_value

    @property
    def ending_value(self) -> float:
        return self.ending_cash + self.ending_positions_value

    @property
    def profit_loss(self) -> float:
        return self.ending_value - self.starting_value