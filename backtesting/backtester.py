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
        moving_average: float,
        shares: int,
    ) -> tuple[list[str], BacktestResult]:
        signals = []
        starting_cash = self.broker.cash
        starting_positions = self.broker.positions.copy()
        starting_price = prices[0] if prices else 0.0
        trades = 0

        starting_positions_value = (
            starting_positions.get(symbol, 0) * starting_price
        )

        for price in prices:
            signal = self.strategy(price, moving_average)
            signals.append(signal)

            if signal == "BUY":
                if self.risk_manager.approve_buy(shares, price):
                    self.broker.buy(symbol, shares, price)
                    trades += 1

            elif signal == "SELL":
                if self.risk_manager.approve_sell(shares, price):
                    if self.broker.positions.get(symbol, 0) >= shares:
                        self.broker.sell(symbol, shares, price)
                        trades += 1

        ending_price = prices[-1] if prices else 0.0
        ending_positions_value = (
            self.broker.positions.get(symbol, 0) * ending_price
        )

        result = BacktestResult(
            starting_cash=starting_cash,
            ending_cash=self.broker.cash,
            trades=trades,
            starting_positions_value=starting_positions_value,
            ending_positions_value=ending_positions_value,
        )

        return signals, result