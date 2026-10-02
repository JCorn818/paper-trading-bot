class Backtester:
    def __init__(self, strategy):
        self.strategy = strategy

    def run(self, prices: list[float], moving_average: float) -> list[str]:
        signals = []

        for price in prices:
            signal = self.strategy(price, moving_average)
            signals.append(signal)

        return signals