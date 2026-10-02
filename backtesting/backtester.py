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
    ) -> list[str]:
        signals = []

        for price in prices:
            signal = self.strategy(price, moving_average)
            signals.append(signal)

            if signal == "BUY":
                if self.risk_manager.approve_buy(shares, price):
                    self.broker.buy(symbol, shares, price)

            elif signal == "SELL":
                if self.risk_manager.approve_sell(shares, price):
                    if self.broker.positions.get(symbol, 0) >= shares:
                        self.broker.sell(symbol, shares, price)

        return signals