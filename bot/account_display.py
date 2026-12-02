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
