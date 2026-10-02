class TradingEngine:
    def __init__(self, strategy, risk_manager, broker):
        self.strategy = strategy
        self.risk_manager = risk_manager
        self.broker = broker

    def process_signal(self, symbol: str, signal: str, shares: int, price: float) -> bool:
        if signal == "BUY":
            if not self.risk_manager.approve_buy(shares, price):
                return False

            self.broker.buy(symbol, shares, price)
            return True

        if signal == "SELL":
            if not self.risk_manager.approve_sell(shares, price):
                return False

            self.broker.sell(symbol, shares, price)
            return True

        if signal == "HOLD":
            return False

        raise ValueError(f"Unknown signal: {signal}")