"""A scorecard for a paper account: is it actually making money, and how reliably?

These numbers describe what happened in the simulation. They do not predict
the future, and a short or lucky run can look great or terrible by chance.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from bot.trading_account import PaperAccount, market_day

MIN_TRADES_SOME = 30
MIN_TRADES_MORE = 100


@dataclass(frozen=True)
class Scorecard:
    name: str
    equity: float
    return_pct: float
    realized_pnl: float
    total_costs: float
    buys: int
    closed_trades: int  # sells
    win_rate_pct: float | None
    avg_win: float | None
    avg_loss: float | None  # shown as a negative number
    profit_factor: float | None  # gross wins / gross losses
    expectancy: float | None  # average profit or loss per closed trade
    worst_drawdown_pct: float
    active_days: int
    trades_per_active_day: float | None
    benchmark_return_pct: float | None
    vs_benchmark_pct: float | None
    reliability: str


def reliability_label(closed_trades: int) -> str:
    if closed_trades < MIN_TRADES_SOME:
        return f"Too early to judge (under {MIN_TRADES_SOME} closed trades)"

    if closed_trades < MIN_TRADES_MORE:
        return "Weak evidence (30-99 closed trades)"

    return "Moderate evidence (100+ closed trades)"


def worst_drawdown_pct(values: list[float]) -> float:
    """Largest peak-to-trough fall, as a positive percentage."""
    if not values:
        return 0.0

    peak = values[0]
    worst = 0.0

    for value in values:
        peak = max(peak, value)

        if peak > 0:
            worst = min(worst, value / peak - 1)

    return round(-worst * 100, 2)


def scorecard(
    name: str,
    account: PaperAccount,
    prices: dict[str, float] | None = None,
    benchmark_return_pct: float | None = None,
) -> Scorecard:
    equity = account.equity(prices)
    sells = [t for t in account.trades if t.realized_pnl is not None]
    wins = [t.realized_pnl for t in sells if t.realized_pnl > 0]
    losses = [t.realized_pnl for t in sells if t.realized_pnl < 0]
    gross_win = sum(wins)
    gross_loss = -sum(losses)

    days = set()

    for trade in account.trades:
        try:
            days.add(market_day(datetime.fromisoformat(trade.timestamp)))
        except ValueError:
            continue

    curve = [account.starting_cash] + [p["equity"] for p in account.equity_history]
    return_pct = (equity / account.starting_cash - 1) * 100

    return Scorecard(
        name=name,
        equity=equity,
        return_pct=round(return_pct, 2),
        realized_pnl=account.realized_pnl,
        total_costs=account.total_costs,
        buys=sum(1 for t in account.trades if t.side == "BUY"),
        closed_trades=len(sells),
        win_rate_pct=round(len(wins) / len(sells) * 100, 1) if sells else None,
        avg_win=round(gross_win / len(wins), 2) if wins else None,
        avg_loss=round(-gross_loss / len(losses), 2) if losses else None,
        profit_factor=round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        expectancy=round(sum(t.realized_pnl for t in sells) / len(sells), 2) if sells else None,
        worst_drawdown_pct=worst_drawdown_pct(curve),
        active_days=len(days),
        trades_per_active_day=(
            round(len(account.trades) / len(days), 1) if days else None
        ),
        benchmark_return_pct=(
            None if benchmark_return_pct is None else round(benchmark_return_pct, 2)
        ),
        vs_benchmark_pct=(
            None if benchmark_return_pct is None
            else round(return_pct - benchmark_return_pct, 2)
        ),
        reliability=reliability_label(len(sells)),
    )
