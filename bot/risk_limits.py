"""Risk limits for automated paper trading.

The engine sizes every buy so that it fits inside all of the limits, and
produces stop-loss / take-profit exits. Selling to reduce risk is always
allowed, even after a daily loss limit has stopped new buys.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math

from bot.trading_account import PaperAccount


def _check_fraction(name: str, value: float, allow_one: bool = True) -> None:
    upper_ok = value <= 1 if allow_one else value < 1

    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
        or not upper_ok
    ):
        bound = "1 (inclusive)" if allow_one else "1 (exclusive)"
        raise ValueError(f"{name} must be greater than 0 and at most {bound}")


@dataclass(frozen=True)
class RiskLimits:
    """All limits are fractions (0.10 = 10%) except where noted."""

    max_trade_value: float = 1_000.0  # dollars per buy order
    max_position_pct: float = 0.10  # of equity, per symbol
    max_open_positions: int = 5
    min_cash_reserve_pct: float = 0.20  # of equity kept in cash
    max_daily_loss_pct: float = 0.03  # stop new buys after this daily drop
    max_trades_per_day: int | None = 20  # None = unlimited
    stop_loss_pct: float = 0.07  # sell when down this much from cost
    take_profit_pct: float | None = 0.15  # sell when up this much; None = off

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_trade_value, bool)
            or not isinstance(self.max_trade_value, (int, float))
            or not math.isfinite(self.max_trade_value)
            or self.max_trade_value <= 0
        ):
            raise ValueError("max_trade_value must be a positive number")

        _check_fraction("max_position_pct", self.max_position_pct)
        _check_fraction("max_daily_loss_pct", self.max_daily_loss_pct)
        _check_fraction("stop_loss_pct", self.stop_loss_pct, allow_one=False)

        if (
            isinstance(self.min_cash_reserve_pct, bool)
            or not isinstance(self.min_cash_reserve_pct, (int, float))
            or not math.isfinite(self.min_cash_reserve_pct)
            or not 0 <= self.min_cash_reserve_pct < 1
        ):
            raise ValueError("min_cash_reserve_pct must be from 0 up to (not including) 1")

        if (
            isinstance(self.max_open_positions, bool)
            or not isinstance(self.max_open_positions, int)
            or self.max_open_positions < 1
        ):
            raise ValueError("max_open_positions must be an integer of at least 1")

        if self.max_trades_per_day is not None and (
            isinstance(self.max_trades_per_day, bool)
            or not isinstance(self.max_trades_per_day, int)
            or self.max_trades_per_day < 1
        ):
            raise ValueError("max_trades_per_day must be an integer of at least 1, or None for unlimited")

        if self.take_profit_pct is not None:
            if (
                isinstance(self.take_profit_pct, bool)
                or not isinstance(self.take_profit_pct, (int, float))
                or not math.isfinite(self.take_profit_pct)
                or self.take_profit_pct <= 0
            ):
                raise ValueError("take_profit_pct must be positive or None")


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    shares: int
    reason: str


@dataclass(frozen=True)
class ExitSignal:
    symbol: str
    kind: str  # "STOP_LOSS" or "TAKE_PROFIT"
    reason: str


class RiskEngine:
    def __init__(self, limits: RiskLimits | None = None):
        self.limits = limits or RiskLimits()

    def daily_loss_hit(self, account: PaperAccount, equity: float) -> bool:
        return account.daily_pnl_pct(equity) <= -self.limits.max_daily_loss_pct

    def size_buy(
        self,
        account: PaperAccount,
        symbol: str,
        price: float,
        equity: float,
        today: date,
        slippage_bps: float | None = None,
    ) -> RiskDecision:
        """Return the largest buy that fits every limit, or a rejection."""
        sym = symbol.strip().upper()
        limits = self.limits

        if not math.isfinite(price) or price <= 0:
            return RiskDecision(False, 0, "Invalid price")

        if not math.isfinite(equity) or equity <= 0:
            return RiskDecision(False, 0, "Account equity is not positive")

        if self.daily_loss_hit(account, equity):
            return RiskDecision(
                False, 0, "Daily loss limit reached; no new buys today"
            )

        if (
            limits.max_trades_per_day is not None
            and account.trades_on(today) >= limits.max_trades_per_day
        ):
            return RiskDecision(False, 0, "Daily trade-count limit reached")

        held = account.positions.get(sym)

        if held is None and len(account.positions) >= limits.max_open_positions:
            return RiskDecision(
                False, 0, "Maximum number of open positions reached"
            )

        costs = account.cost_model
        fill = costs.fill_price("BUY", price, slippage_bps)
        unit_cost = fill + costs.commission_per_share
        held_value = held.shares * price if held else 0.0
        reserve = limits.min_cash_reserve_pct * equity

        caps = {
            "max trade value": math.floor(limits.max_trade_value / unit_cost),
            "max position size": math.floor(
                (limits.max_position_pct * equity - held_value) / unit_cost
            ),
            "cash reserve": math.floor(
                (account.cash - reserve - costs.commission_per_trade) / unit_cost
            ),
        }

        binding = min(caps, key=caps.get)
        shares = caps[binding]

        if shares < 1:
            return RiskDecision(False, 0, f"No room under the {binding} limit")

        return RiskDecision(True, shares, f"Sized by the {binding} limit")

    def check_sell(
        self,
        account: PaperAccount,
        symbol: str,
        shares: int | None = None,
    ) -> RiskDecision:
        """Sells are allowed whenever shares are held (they reduce risk)."""
        sym = symbol.strip().upper()
        held = account.positions.get(sym)

        if held is None:
            return RiskDecision(False, 0, f"No {sym} position to sell")

        quantity = held.shares if shares is None else min(shares, held.shares)

        if quantity < 1:
            return RiskDecision(False, 0, "Nothing to sell")

        return RiskDecision(True, quantity, "Sell allowed")

    def exit_signals(
        self,
        account: PaperAccount,
        prices: dict[str, float],
    ) -> list[ExitSignal]:
        """Find positions that hit the stop-loss or take-profit level."""
        exits = []
        limits = self.limits

        for symbol, position in account.positions.items():
            price = prices.get(symbol)

            if price is None or not math.isfinite(price) or price <= 0:
                continue

            change = price / position.avg_cost - 1

            if change <= -limits.stop_loss_pct:
                exits.append(
                    ExitSignal(
                        symbol,
                        "STOP_LOSS",
                        f"Down {abs(change):.1%} from cost "
                        f"(stop-loss {limits.stop_loss_pct:.1%})",
                    )
                )
            elif (
                limits.take_profit_pct is not None
                and change >= limits.take_profit_pct
            ):
                exits.append(
                    ExitSignal(
                        symbol,
                        "TAKE_PROFIT",
                        f"Up {change:.1%} from cost "
                        f"(take-profit {limits.take_profit_pct:.1%})",
                    )
                )

        return exits
