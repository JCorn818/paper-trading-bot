"""A persistent paper-trading account.

Tracks cash, positions (with cost basis), every trade, and an equity history,
and saves all of it to a JSON file so the portfolio survives restarts.
Paper money only: nothing here talks to a broker.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
import json
import math
import os
from pathlib import Path
import tempfile
from zoneinfo import ZoneInfo

from bot.execution_costs import CostModel
from bot.fileutil import replace_file

MARKET_TZ = ZoneInfo("America/New_York")
SCHEMA_VERSION = 1
MAX_EQUITY_POINTS = 5000


class AccountFileError(Exception):
    """The saved account file is missing required data or is corrupt."""


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def market_day(moment: datetime) -> date:
    """Return the US-market calendar date (New York time) for a moment."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)

    return moment.astimezone(MARKET_TZ).date()


def _stamp(timestamp: datetime | str | None) -> str:
    if timestamp is None:
        return utc_now().isoformat()

    if isinstance(timestamp, str):
        return timestamp

    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)

    return timestamp.isoformat()


def _clean_symbol(symbol: str) -> str:
    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("Stock symbol cannot be empty")

    return symbol.strip().upper()


def _check_shares(shares: int) -> None:
    if isinstance(shares, bool) or not isinstance(shares, int) or shares <= 0:
        raise ValueError("Shares must be a positive integer")


def _check_price(price: float) -> None:
    if (
        isinstance(price, bool)
        or not isinstance(price, (int, float))
        or not math.isfinite(price)
        or price <= 0
    ):
        raise ValueError("Price must be a positive finite number")


def _is_number(value) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


@dataclass
class Position:
    symbol: str
    shares: int
    avg_cost: float  # per share, including buy commissions
    opened_at: str
    last_price: float | None = None


@dataclass(frozen=True)
class AccountTrade:
    timestamp: str
    symbol: str
    side: str
    shares: int
    reference_price: float  # the price the order was based on
    fill_price: float  # after slippage
    commission: float
    cash_change: float  # negative for buys, positive for sells
    realized_pnl: float | None  # only for sells, after all costs
    reason: str = ""


class PaperAccount:
    """Simulated cash and positions with costs and JSON persistence."""

    def __init__(
        self,
        starting_cash: float = 10_000.0,
        cost_model: CostModel | None = None,
    ):
        if (
            not _is_number(starting_cash)
            or starting_cash <= 0
        ):
            raise ValueError("Starting cash must be a positive number")

        self.starting_cash = float(starting_cash)
        self.cash = float(starting_cash)
        self.cost_model = cost_model or CostModel()
        self.positions: dict[str, Position] = {}
        self.trades: list[AccountTrade] = []
        self.equity_history: list[dict] = []
        self.last_candle: dict[str, str] = {}
        self.day_start: dict | None = None
        self.created_at = utc_now().isoformat()

    # ------------------------------------------------------------------
    # Trading
    # ------------------------------------------------------------------

    def buy(
        self,
        symbol: str,
        shares: int,
        price: float,
        timestamp: datetime | str | None = None,
        reason: str = "",
        slippage_bps: float | None = None,
    ) -> AccountTrade:
        sym = _clean_symbol(symbol)
        _check_shares(shares)
        _check_price(price)

        fill = self.cost_model.fill_price("BUY", price, slippage_bps)
        commission = self.cost_model.commission(shares)
        total = round(fill * shares + commission, 8)

        if total > self.cash + 1e-9:
            raise ValueError(
                f"Not enough cash: need ${total:,.2f}, have ${self.cash:,.2f}"
            )

        stamp = _stamp(timestamp)
        self.cash = round(self.cash - total, 8)

        position = self.positions.get(sym)

        if position is None:
            self.positions[sym] = Position(
                symbol=sym,
                shares=shares,
                avg_cost=round(total / shares, 8),
                opened_at=stamp,
                last_price=float(price),
            )
        else:
            old_basis = position.avg_cost * position.shares
            position.shares += shares
            position.avg_cost = round(
                (old_basis + total) / position.shares, 8
            )
            position.last_price = float(price)

        trade = AccountTrade(
            timestamp=stamp,
            symbol=sym,
            side="BUY",
            shares=shares,
            reference_price=float(price),
            fill_price=fill,
            commission=commission,
            cash_change=-total,
            realized_pnl=None,
            reason=reason,
        )
        self.trades.append(trade)
        return trade

    def sell(
        self,
        symbol: str,
        shares: int,
        price: float,
        timestamp: datetime | str | None = None,
        reason: str = "",
        slippage_bps: float | None = None,
    ) -> AccountTrade:
        sym = _clean_symbol(symbol)
        _check_shares(shares)
        _check_price(price)

        position = self.positions.get(sym)
        held = position.shares if position else 0

        if shares > held:
            raise ValueError(
                f"Not enough shares of {sym}: tried to sell {shares}, hold {held}"
            )

        fill = self.cost_model.fill_price("SELL", price, slippage_bps)
        commission = self.cost_model.commission(shares)
        proceeds = round(fill * shares - commission, 8)
        realized = round(proceeds - position.avg_cost * shares, 8)

        stamp = _stamp(timestamp)
        self.cash = round(self.cash + proceeds, 8)
        position.shares -= shares
        position.last_price = float(price)

        if position.shares == 0:
            del self.positions[sym]

        trade = AccountTrade(
            timestamp=stamp,
            symbol=sym,
            side="SELL",
            shares=shares,
            reference_price=float(price),
            fill_price=fill,
            commission=commission,
            cash_change=proceeds,
            realized_pnl=realized,
            reason=reason,
        )
        self.trades.append(trade)
        return trade

    # ------------------------------------------------------------------
    # Valuation
    # ------------------------------------------------------------------

    def _price_for(self, position: Position, prices: dict[str, float] | None) -> float:
        if prices is not None:
            price = prices.get(position.symbol)

            if _is_number(price) and price > 0:
                return float(price)

        if position.last_price is not None:
            return position.last_price

        return position.avg_cost

    def equity(self, prices: dict[str, float] | None = None) -> float:
        """Cash plus the market value of all positions.

        A held symbol with no usable price falls back to its last known
        price, then to its cost, so a data hiccup never crashes the page.
        """
        value = self.cash

        for position in self.positions.values():
            value += position.shares * self._price_for(position, prices)

        return round(value, 2)

    def unrealized_pnl(self, prices: dict[str, float] | None = None) -> float:
        total = 0.0

        for position in self.positions.values():
            price = self._price_for(position, prices)
            total += (price - position.avg_cost) * position.shares

        return round(total, 2)

    @property
    def realized_pnl(self) -> float:
        return round(
            sum(t.realized_pnl for t in self.trades if t.realized_pnl is not None),
            2,
        )

    @property
    def total_costs(self) -> float:
        """Commissions plus estimated slippage paid so far."""
        total = 0.0

        for trade in self.trades:
            total += trade.commission
            total += abs(trade.fill_price - trade.reference_price) * trade.shares

        return round(total, 2)

    def profit_loss(self, prices: dict[str, float] | None = None) -> float:
        return round(self.equity(prices) - self.starting_cash, 2)

    def mark(
        self,
        prices: dict[str, float],
        timestamp: datetime | str | None = None,
    ) -> float:
        """Update last-known prices and record an equity snapshot."""
        for position in self.positions.values():
            price = prices.get(position.symbol)

            if _is_number(price) and price > 0:
                position.last_price = float(price)

        equity = self.equity(prices)
        self.equity_history.append(
            {
                "timestamp": _stamp(timestamp),
                "equity": equity,
                "cash": round(self.cash, 2),
            }
        )

        if len(self.equity_history) > MAX_EQUITY_POINTS:
            self.equity_history = self.equity_history[-MAX_EQUITY_POINTS:]

        return equity

    # ------------------------------------------------------------------
    # Daily tracking (used by the risk limits)
    # ------------------------------------------------------------------

    def begin_day(self, equity: float, today: date) -> None:
        """Remember the equity at the start of each market day."""
        if self.day_start is None or self.day_start.get("date") != today.isoformat():
            self.day_start = {"date": today.isoformat(), "equity": float(equity)}

    def daily_pnl_pct(self, equity: float) -> float:
        """Fractional change in equity since the start of today."""
        if not self.day_start or self.day_start["equity"] <= 0:
            return 0.0

        return equity / self.day_start["equity"] - 1

    def trades_on(self, day: date) -> int:
        count = 0

        for trade in self.trades:
            try:
                moment = datetime.fromisoformat(trade.timestamp)
            except ValueError:
                continue

            if market_day(moment) == day:
                count += 1

        return count

    # ------------------------------------------------------------------
    # Reset
    # ------------------------------------------------------------------

    def reset(self, starting_cash: float | None = None) -> None:
        """Erase all positions and history, keeping the cost model."""
        fresh = PaperAccount(
            starting_cash=(
                self.starting_cash if starting_cash is None else starting_cash
            ),
            cost_model=self.cost_model,
        )
        self.__dict__.update(fresh.__dict__)

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "schema_version": SCHEMA_VERSION,
            "created_at": self.created_at,
            "starting_cash": self.starting_cash,
            "cash": self.cash,
            "cost_model": self.cost_model.to_dict(),
            "positions": {
                symbol: asdict(position)
                for symbol, position in self.positions.items()
            },
            "trades": [asdict(trade) for trade in self.trades],
            "equity_history": self.equity_history,
            "last_candle": self.last_candle,
            "day_start": self.day_start,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PaperAccount":
        try:
            if not isinstance(data, dict):
                raise AccountFileError("Account file must contain a JSON object")

            if data.get("schema_version") != SCHEMA_VERSION:
                raise AccountFileError(
                    f"Unsupported account file version: {data.get('schema_version')!r}"
                )

            account = cls(
                starting_cash=data["starting_cash"],
                cost_model=CostModel.from_dict(data.get("cost_model", {})),
            )

            if not _is_number(data["cash"]) or data["cash"] < 0:
                raise AccountFileError("Saved cash must be a non-negative number")

            account.cash = float(data["cash"])
            account.created_at = str(data.get("created_at", account.created_at))

            for symbol, raw in data.get("positions", {}).items():
                shares = raw["shares"]

                if (
                    isinstance(shares, bool)
                    or not isinstance(shares, int)
                    or shares <= 0
                    or not _is_number(raw["avg_cost"])
                    or raw["avg_cost"] <= 0
                ):
                    raise AccountFileError(f"Invalid saved position for {symbol}")

                last_price = raw.get("last_price")

                account.positions[symbol] = Position(
                    symbol=symbol,
                    shares=shares,
                    avg_cost=float(raw["avg_cost"]),
                    opened_at=str(raw["opened_at"]),
                    last_price=float(last_price) if _is_number(last_price) else None,
                )

            for raw in data.get("trades", []):
                account.trades.append(AccountTrade(**raw))

            history = data.get("equity_history", [])

            if not isinstance(history, list):
                raise AccountFileError("equity_history must be a list")

            account.equity_history = history
            account.last_candle = dict(data.get("last_candle", {}))
            account.day_start = data.get("day_start")
            return account

        except AccountFileError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise AccountFileError(f"Account file is invalid: {exc}") from exc

    def save(self, path: str | Path) -> None:
        """Write the account to disk atomically (never leaves a half file)."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)

        handle = tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=target.parent,
            prefix=target.name + ".",
            suffix=".tmp",
            delete=False,
        )

        try:
            with handle:
                json.dump(self.to_dict(), handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())

            replace_file(handle.name, target)
        except BaseException:
            try:
                os.unlink(handle.name)
            except OSError:
                pass
            raise

    @classmethod
    def load(cls, path: str | Path) -> "PaperAccount":
        target = Path(path)

        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise AccountFileError(f"Account file is not valid JSON: {exc}") from exc

        return cls.from_dict(data)

    @classmethod
    def load_or_create(
        cls,
        path: str | Path,
        starting_cash: float = 10_000.0,
        cost_model: CostModel | None = None,
    ) -> "PaperAccount":
        """Load the saved account, or start a new one if no file exists.

        A new account is not written until you call save().
        """
        if Path(path).exists():
            return cls.load(path)

        return cls(starting_cash=starting_cash, cost_model=cost_model)


def back_up_corrupt_file(path: str | Path) -> Path:
    """Move an unreadable account file aside so a fresh one can be started."""
    source = Path(path)
    stamp = utc_now().strftime("%Y%m%d%H%M%S")
    backup = source.with_name(f"{source.name}.corrupt-{stamp}")
    replace_file(source, backup)
    return backup
