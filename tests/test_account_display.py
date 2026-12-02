from datetime import datetime, timezone

from bot.account_display import (
    actions_frame,
    equity_frame,
    positions_frame,
    trades_frame,
)
from bot.auto_trader import CycleReport, SymbolAction
from bot.execution_costs import CostModel
from bot.trading_account import PaperAccount


def make_account():
    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    account.buy("AAPL", 10, 100.0)
    account.buy("MSFT", 5, 200.0)
    account.sell("MSFT", 5, 210.0)
    account.mark({"AAPL": 110.0}, datetime(2026, 12, 1, tzinfo=timezone.utc))
    return account


def test_positions_frame():
    frame = positions_frame(make_account())

    assert list(frame["Symbol"]) == ["AAPL"]
    assert frame.loc[0, "Market value ($)"] == 1100.0
    assert frame.loc[0, "Unrealized P&L ($)"] == 100.0
    assert frame.loc[0, "Unrealized P&L (%)"] == 10.0


def test_trades_frame_is_newest_first_with_realized_pnl_on_sells():
    frame = trades_frame(make_account())

    assert list(frame["Side"]) == ["SELL", "BUY", "BUY"]
    assert frame.loc[0, "Realized P&L ($)"] == 50.0


def test_equity_frame():
    frame = equity_frame(make_account())

    assert list(frame.columns) == ["Equity ($)"]
    assert frame["Equity ($)"].iloc[-1] == 10_150.0


def test_empty_account_gives_empty_frames():
    account = PaperAccount()

    assert positions_frame(account).empty
    assert trades_frame(account).empty
    assert equity_frame(account).empty


def test_actions_frame():
    report = CycleReport(
        timestamp="t",
        actions=[SymbolAction("AAPL", "BUY", "BUY", "crossover", shares=3, price=101.234)],
    )
    frame = actions_frame(report)

    assert frame.loc[0, "Price ($)"] == 101.23
    assert frame.loc[0, "Shares"] == 3
