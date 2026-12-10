"""Turn the paper account and cycle reports into tables for the dashboard."""

import pandas as pd

from bot.auto_trader import CycleReport
from bot.trading_account import PaperAccount


def positions_frame(account: PaperAccount) -> pd.DataFrame:
    rows = []

    for position in account.positions.values():
        price = (
            position.last_price
            if position.last_price is not None
            else position.avg_cost
        )
        value = position.shares * price
        pnl = (price - position.avg_cost) * position.shares

        rows.append(
            {
                "Symbol": position.symbol,
                "Shares": position.shares,
                "Avg cost ($)": round(position.avg_cost, 2),
                "Last price ($)": round(price, 2),
                "Market value ($)": round(value, 2),
                "Unrealized P&L ($)": round(pnl, 2),
                "Unrealized P&L (%)": round(
                    (price / position.avg_cost - 1) * 100, 2
                ),
                "Opened": position.opened_at,
            }
        )

    return pd.DataFrame(rows)


def trades_frame(account: PaperAccount, limit: int = 200) -> pd.DataFrame:
    rows = []

    for trade in reversed(account.trades[-limit:]):
        rows.append(
            {
                "Time": trade.timestamp,
                "Symbol": trade.symbol,
                "Side": trade.side,
                "Shares": trade.shares,
                "Fill price ($)": round(trade.fill_price, 4),
                "Commission ($)": round(trade.commission, 2),
                "Realized P&L ($)": (
                    None if trade.realized_pnl is None
                    else round(trade.realized_pnl, 2)
                ),
                "Reason": trade.reason,
            }
        )

    return pd.DataFrame(rows)


def equity_frame(account: PaperAccount) -> pd.DataFrame:
    if not account.equity_history:
        return pd.DataFrame()

    frame = pd.DataFrame(account.equity_history)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame = frame.dropna(subset=["timestamp"])
    return frame.set_index("timestamp")[["equity"]].rename(
        columns={"equity": "Equity ($)"}
    )


def actions_frame(report: CycleReport) -> pd.DataFrame:
    rows = []

    for action in report.actions:
        rows.append(
            {
                "Symbol": action.symbol,
                "Action": action.action,
                "Signal": action.signal,
                "Shares": action.shares or None,
                "Price ($)": (
                    None if action.price is None else round(action.price, 2)
                ),
                "Why": action.reason,
                "AI": action.ai_note,
            }
        )

    return pd.DataFrame(rows)


# ----------------------- side-by-side comparison -----------------------


def _fmt(value, template="{:,.2f}"):
    return "-" if value is None else template.format(value)


def scorecard_frame(cards, benchmark_return_pct=None) -> pd.DataFrame:
    """Metrics as rows, one column per account."""
    rows = {
        "Equity ($)": lambda c: _fmt(c.equity),
        "Return (%)": lambda c: _fmt(c.return_pct, "{:+.2f}"),
        "Buy-and-hold SPY (%)": lambda c: _fmt(c.benchmark_return_pct, "{:+.2f}"),
        "Beat SPY by (%)": lambda c: _fmt(c.vs_benchmark_pct, "{:+.2f}"),
        "Realized P&L ($)": lambda c: _fmt(c.realized_pnl),
        "Costs paid ($)": lambda c: _fmt(c.total_costs),
        "Buys": lambda c: str(c.buys),
        "Closed trades": lambda c: str(c.closed_trades),
        "Win rate (%)": lambda c: _fmt(c.win_rate_pct, "{:.1f}"),
        "Average win ($)": lambda c: _fmt(c.avg_win),
        "Average loss ($)": lambda c: _fmt(c.avg_loss),
        "Profit factor": lambda c: _fmt(c.profit_factor),
        "Avg profit per closed trade ($)": lambda c: _fmt(c.expectancy),
        "Worst drawdown (%)": lambda c: _fmt(c.worst_drawdown_pct),
        "Trades per active day": lambda c: _fmt(c.trades_per_active_day, "{:.1f}"),
        "How much to trust this": lambda c: c.reliability,
    }

    return pd.DataFrame(
        {card.name: {label: fn(card) for label, fn in rows.items()} for card in cards}
    )


def comparison_curve(experiment) -> pd.DataFrame:
    """Equity over time for each account, plus SPY scaled to the same start."""
    series = {}

    for arm in experiment.arms:
        history = experiment.accounts[arm.name].equity_history

        if history:
            frame = pd.DataFrame(history)
            frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
            frame = frame.dropna(subset=["timestamp"]).drop_duplicates("timestamp")
            series[arm.label] = frame.set_index("timestamp")["equity"]

    points = experiment.meta["benchmark"]

    if points and series:
        start_cash = next(iter(experiment.accounts.values())).starting_cash
        frame = pd.DataFrame(points)
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
        frame = frame.dropna(subset=["timestamp"]).drop_duplicates("timestamp")
        first = frame["price"].iloc[0]
        series["Buy-and-hold SPY"] = (
            frame.set_index("timestamp")["price"] / first * start_cash
        ).round(2)

    if not series:
        return pd.DataFrame()

    return pd.DataFrame(series).sort_index().ffill()
