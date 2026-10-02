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
        trades = 0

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

        result = BacktestResult(
            starting_cash=starting_cash,
            ending_cash=self.broker.cash,
            trades=trades,
        )

        return signals, result