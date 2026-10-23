
from backtesting.results import BacktestResult


class Backtester:
    def __init__(self, strategy, risk_manager, broker):
        self.strategy = strategy
        self.risk_manager = risk_manager
        self.broker = broker

    def run(
        self,
        symbol: str,
        prices: list[float],
        moving_average: float | None,
        shares: int,
        moving_average_period: int | None = None,
    ) -> tuple[list[str], BacktestResult]:
        if moving_average_period is not None and moving_average_period < 1:
            raise ValueError("Moving average period must be at least 1")

        if moving_average_period is None and moving_average is None:
            raise ValueError(
                "Provide a moving average or a moving average period"
            )

        signals = []
        equity_curve = []

        starting_cash = self.broker.cash
        starting_positions = self.broker.positions.copy()
        starting_price = prices[0] if prices else None
        trades = 0

        starting_positions_value = 0.0
        if starting_price is not None:
            starting_positions_value = (
                starting_positions.get(symbol, 0) * starting_price
            )

        for index, price in enumerate(prices):
            if moving_average_period is not None:
                # Use earlier prices only, never future prices.
                if index < moving_average_period:
                    signals.append("HOLD")
                    equity_curve.append(
                        self.broker.cash
                        + self.broker.positions.get(symbol, 0) * price
                    )
                    continue

                previous_prices = prices[
                    index - moving_average_period:index
                ]
                current_average = sum(previous_prices) / len(previous_prices)
            else:
                current_average = moving_average

            signal = self.strategy(price, current_average)
            signals.append(signal)

            if signal == "BUY":
                trade_cost = shares * price

                if (
                    self.risk_manager.approve_buy(shares, price)
                    and trade_cost <= self.broker.cash
                ):
                    self.broker.buy(symbol, shares, price)
                    trades += 1

            elif signal == "SELL":
                if self.risk_manager.approve_sell(shares, price):
                    if self.broker.positions.get(symbol, 0) >= shares:
                        self.broker.sell(symbol, shares, price)
                        trades += 1

            # Record cash plus the market value of this symbol's holdings.
            equity_curve.append(
                self.broker.cash
                + self.broker.positions.get(symbol, 0) * price
            )

        ending_price = prices[-1] if prices else None
        ending_positions_value = 0.0

        if ending_price is not None:
            ending_positions_value = (
                self.broker.positions.get(symbol, 0) * ending_price
            )

        result = BacktestResult(
            starting_cash=starting_cash,
            ending_cash=self.broker.cash,
            trades=trades,
            starting_positions_value=starting_positions_value,
            ending_positions_value=ending_positions_value,
            equity_curve=equity_curve,
        )

        return signals, result
