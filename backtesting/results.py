
class BacktestResult:
    def __init__(
        self,
        starting_cash: float,
        ending_cash: float,
        trades: int,
        starting_positions_value: float = 0.0,
        ending_positions_value: float = 0.0,
        equity_curve: list[float] | None = None,
    ):
        self.starting_cash = starting_cash
        self.ending_cash = ending_cash
        self.trades = trades
        self.starting_positions_value = starting_positions_value
        self.ending_positions_value = ending_positions_value
        self.equity_curve = (
            equity_curve if equity_curve is not None else []
        )

    @property
    def starting_value(self) -> float:
        return self.starting_cash + self.starting_positions_value

    @property
    def ending_value(self) -> float:
        return self.ending_cash + self.ending_positions_value

    @property
    def profit_loss(self) -> float:
        return self.ending_value - self.starting_value

    @property
    def total_return(self) -> float:
        if self.starting_value <= 0:
            return 0.0

        return self.profit_loss / self.starting_value

    @property
    def max_drawdown(self) -> float:
        values = [self.starting_value, *self.equity_curve]

        if self.starting_value <= 0:
            return 0.0

        peak = self.starting_value
        largest_drawdown = 0.0

        for value in values[1:]:
            if peak > 0:
                drawdown = (peak - value) / peak
                largest_drawdown = max(largest_drawdown, drawdown)

            peak = max(peak, value)

        return largest_drawdown