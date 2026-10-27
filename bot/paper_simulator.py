
from dataclasses import dataclass
from datetime import datetime
import math


@dataclass(frozen=True)
class PaperTrade:
    """Record of a simulated trade."""

    timestamp: datetime
    symbol: str
    side: str
    shares: int
    price: float
    total: float


class PaperSimulator:
    """Manage a simulated portfolio without placing real orders."""

    def __init__(self, starting_cash: float = 10_000.0):
        if (
            not isinstance(starting_cash, (int, float))
            or isinstance(starting_cash, bool)
            or not math.isfinite(starting_cash)
            or starting_cash <= 0
        ):
            raise ValueError("Starting cash must be a positive number")

        self.starting_cash = float(starting_cash)
        self.cash = float(starting_cash)
        self.positions: dict[str, int] = {}
        self.trades: list[PaperTrade] = []
        self._processed_candles: set[tuple[str, datetime]] = set()

    def process_candle(
        self,
        symbol: str,
        timestamp: datetime,
        price: float,
        signal: str,
        shares: int = 1,
    ) -> PaperTrade | None:
        """Process one candle and optionally execute a simulated trade."""

        cleaned_symbol = symbol.strip().upper()

        if not cleaned_symbol:
            raise ValueError("Stock symbol cannot be empty")

        if not isinstance(timestamp, datetime):
            raise ValueError("Timestamp must be a datetime")

        if (
            not isinstance(price, (int, float))
            or isinstance(price, bool)
            or not math.isfinite(price)
            or price <= 0
        ):
            raise ValueError("Price must be a positive finite number")

        if (
            not isinstance(shares, int)
            or isinstance(shares, bool)
            or shares <= 0
        ):
            raise ValueError("Shares must be a positive integer")

        cleaned_signal = signal.strip().upper()

        if cleaned_signal not in {"BUY", "SELL", "HOLD"}:
            raise ValueError("Signal must be BUY, SELL, or HOLD")

        candle_key = (cleaned_symbol, timestamp)

        if candle_key in self._processed_candles:
            return None

        self._processed_candles.add(candle_key)

        if cleaned_signal == "BUY":
            total = float(price) * shares

            if total > self.cash:
                return None

            self.cash = round(self.cash - total, 8)
            self.positions[cleaned_symbol] = (
                self.positions.get(cleaned_symbol, 0) + shares
            )

        elif cleaned_signal == "SELL":
            owned_shares = self.positions.get(cleaned_symbol, 0)

            if shares > owned_shares:
                return None

            total = float(price) * shares
            self.cash = round(self.cash + total, 8)
            remaining_shares = owned_shares - shares

            if remaining_shares:
                self.positions[cleaned_symbol] = remaining_shares
            else:
                self.positions.pop(cleaned_symbol, None)

        else:
            return None

        trade = PaperTrade(
            timestamp=timestamp,
            symbol=cleaned_symbol,
            side=cleaned_signal,
            shares=shares,
            price=float(price),
            total=round(float(price) * shares, 8),
        )

        self.trades.append(trade)
        return trade

    def portfolio_value(
        self,
        latest_prices: dict[str, float],
    ) -> float:
        """Calculate cash plus the market value of open positions."""

        holdings_value = 0.0

        for symbol, shares in self.positions.items():
            if symbol not in latest_prices:
                raise ValueError(
                    f"Missing latest price for held symbol {symbol}"
                )

            price = latest_prices[symbol]

            if (
                not isinstance(price, (int, float))
                or isinstance(price, bool)
                or not math.isfinite(price)
                or price <= 0
            ):
                raise ValueError(
                    f"Invalid latest price for {symbol}"
                )

            holdings_value += shares * float(price)

        return round(self.cash + holdings_value, 2)

    def profit_loss(
        self,
        latest_prices: dict[str, float],
    ) -> float:
        """Calculate total simulated profit or loss."""

        return round(
            self.portfolio_value(latest_prices) - self.starting_cash,
            2,
        )
