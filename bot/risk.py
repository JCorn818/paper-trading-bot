class RiskManager:
    def __init__(self, max_trade_value: float = 1000.0):
        self.max_trade_value = max_trade_value

    def approve_buy(self, shares: int, price: float) -> bool:
        trade_value = shares * price

        if shares <= 0 or price <= 0:
            return False

        return trade_value <= self.max_trade_value

    def approve_sell(self, shares: int, price: float) -> bool:
        if shares <= 0 or price <= 0:
            return False

        return True