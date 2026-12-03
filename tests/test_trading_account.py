from datetime import date, datetime, timezone
import json

import pytest

from bot.execution_costs import CostModel
from bot.trading_account import (
    AccountFileError,
    PaperAccount,
    back_up_corrupt_file,
    market_day,
)

FREE = CostModel(slippage_bps=0)


def make(cash=10_000.0, costs=FREE):
    return PaperAccount(starting_cash=cash, cost_model=costs)


def test_buy_reduces_cash_and_creates_position():
    account = make()
    trade = account.buy("aapl", 10, 100.0)

    assert trade.side == "BUY"
    assert account.cash == 9_000.0
    assert account.positions["AAPL"].shares == 10
    assert account.positions["AAPL"].avg_cost == 100.0


def test_second_buy_averages_cost():
    account = make()
    account.buy("AAPL", 10, 100.0)
    account.buy("AAPL", 10, 120.0)

    assert account.positions["AAPL"].shares == 20
    assert account.positions["AAPL"].avg_cost == pytest.approx(110.0)


def test_sell_records_realized_profit_and_removes_empty_position():
    account = make()
    account.buy("AAPL", 10, 100.0)
    trade = account.sell("AAPL", 10, 110.0)

    assert trade.realized_pnl == pytest.approx(100.0)
    assert "AAPL" not in account.positions
    assert account.cash == pytest.approx(10_100.0)
    assert account.realized_pnl == pytest.approx(100.0)


def test_partial_sell_keeps_remaining_shares_and_cost():
    account = make()
    account.buy("AAPL", 10, 100.0)
    account.sell("AAPL", 4, 90.0)

    assert account.positions["AAPL"].shares == 6
    assert account.positions["AAPL"].avg_cost == 100.0
    assert account.realized_pnl == pytest.approx(-40.0)


def test_costs_reduce_profit():
    costs = CostModel(commission_per_trade=1.0, slippage_bps=10)
    account = make(costs=costs)
    account.buy("AAPL", 10, 100.0)  # fills at 100.10, +$1 commission
    trade = account.sell("AAPL", 10, 100.0)  # fills at 99.90, -$1 commission

    # Bought 1001.00 + 1.00, sold 999.00 - 1.00 => lost $4.00 in total.
    assert trade.realized_pnl == pytest.approx(-4.0)
    assert account.cash == pytest.approx(10_000.0 - 4.0)
    assert account.total_costs == pytest.approx(4.0)


def test_rejects_overspending_and_overselling():
    account = make(cash=500.0)

    with pytest.raises(ValueError, match="Not enough cash"):
        account.buy("AAPL", 10, 100.0)

    account.buy("AAPL", 2, 100.0)

    with pytest.raises(ValueError, match="Not enough shares"):
        account.sell("AAPL", 3, 100.0)

    with pytest.raises(ValueError, match="Not enough shares"):
        account.sell("MSFT", 1, 100.0)

    assert account.cash == 300.0  # failed orders changed nothing


def test_rejects_bad_inputs():
    account = make()

    with pytest.raises(ValueError):
        account.buy("", 1, 10.0)

    with pytest.raises(ValueError):
        account.buy("AAPL", 0, 10.0)

    with pytest.raises(ValueError):
        account.buy("AAPL", 1.5, 10.0)

    with pytest.raises(ValueError):
        account.buy("AAPL", 1, float("nan"))

    with pytest.raises(ValueError):
        PaperAccount(starting_cash=0)


def test_equity_uses_prices_then_last_price_then_cost():
    account = make()
    account.buy("AAPL", 10, 100.0)

    assert account.equity({"AAPL": 110.0}) == 10_100.0
    assert account.equity({}) == 10_000.0  # falls back to last known 100
    assert account.unrealized_pnl({"AAPL": 90.0}) == -100.0
    assert account.profit_loss({"AAPL": 110.0}) == 100.0


def test_mark_records_equity_history():
    account = make()
    account.buy("AAPL", 10, 100.0)
    equity = account.mark({"AAPL": 105.0})

    assert equity == 10_050.0
    assert account.equity_history[-1]["equity"] == 10_050.0
    assert account.positions["AAPL"].last_price == 105.0


def test_daily_tracking_and_trade_counts():
    account = make()
    day = date(2026, 12, 1)

    account.begin_day(10_000.0, day)
    account.begin_day(9_000.0, day)  # same day: ignored

    assert account.daily_pnl_pct(9_700.0) == pytest.approx(-0.03)

    account.begin_day(9_700.0, date(2026, 12, 2))  # new day resets

    assert account.daily_pnl_pct(9_700.0) == 0.0

    stamp = datetime(2026, 12, 2, 15, 0, tzinfo=timezone.utc)
    account.buy("AAPL", 1, 10.0, timestamp=stamp)
    account.buy("MSFT", 1, 10.0, timestamp=stamp)

    assert account.trades_on(date(2026, 12, 2)) == 2
    assert account.trades_on(date(2026, 12, 1)) == 0


def test_market_day_uses_new_york_time():
    # 03:00 UTC on Dec 2 is still the evening of Dec 1 in New York.
    moment = datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc)

    assert market_day(moment) == date(2026, 12, 1)


def test_save_and_load_round_trip(tmp_path):
    path = tmp_path / "data" / "account.json"
    account = make(costs=CostModel(1.0, 0.0, 5.0))
    account.buy("AAPL", 10, 100.0)
    account.sell("AAPL", 4, 110.0)
    account.mark({"AAPL": 111.0})
    account.last_candle["AAPL"] = "2026-12-01T00:00:00-05:00"
    account.begin_day(10_000.0, date(2026, 12, 1))
    account.save(path)

    loaded = PaperAccount.load(path)

    assert loaded.cash == pytest.approx(account.cash)
    assert loaded.positions["AAPL"].shares == 6
    assert loaded.positions["AAPL"].avg_cost == pytest.approx(
        account.positions["AAPL"].avg_cost
    )
    assert loaded.trades == account.trades
    assert loaded.equity_history == account.equity_history
    assert loaded.last_candle == account.last_candle
    assert loaded.day_start == account.day_start
    assert loaded.cost_model == account.cost_model
    assert not list(path.parent.glob("*.tmp"))  # no leftovers


def test_load_or_create_returns_fresh_account_when_no_file(tmp_path):
    account = PaperAccount.load_or_create(tmp_path / "missing.json", 2_500.0)

    assert account.cash == 2_500.0
    assert not (tmp_path / "missing.json").exists()


def test_corrupt_file_raises_clear_error_and_can_be_backed_up(tmp_path):
    path = tmp_path / "account.json"
    path.write_text("{not json", encoding="utf-8")

    with pytest.raises(AccountFileError, match="not valid JSON"):
        PaperAccount.load(path)

    backup = back_up_corrupt_file(path)

    assert backup.exists()
    assert not path.exists()


def test_bad_contents_are_rejected(tmp_path):
    path = tmp_path / "account.json"
    good = make().to_dict()

    for broken in (
        {**good, "schema_version": 99},
        {**good, "cash": -5},
        {**good, "positions": {"AAPL": {"shares": 0, "avg_cost": 10, "opened_at": "x"}}},
        {k: v for k, v in good.items() if k != "starting_cash"},
        [],
    ):
        path.write_text(json.dumps(broken), encoding="utf-8")

        with pytest.raises(AccountFileError):
            PaperAccount.load(path)


def test_reset_clears_everything_but_keeps_cost_model():
    costs = CostModel(1.0, 0.0, 5.0)
    account = make(costs=costs)
    account.buy("AAPL", 1, 10.0)
    account.reset(5_000.0)

    assert account.cash == 5_000.0
    assert account.starting_cash == 5_000.0
    assert account.positions == {}
    assert account.trades == []
    assert account.cost_model == costs


def test_slippage_override_applies_to_buys_and_sells():
    account = make(costs=CostModel(slippage_bps=0))
    buy = account.buy("THIN", 10, 10.0, slippage_bps=200)  # 2%
    sell = account.sell("THIN", 10, 10.0, slippage_bps=200)

    assert buy.fill_price == pytest.approx(10.2)
    assert sell.fill_price == pytest.approx(9.8)
    assert sell.realized_pnl == pytest.approx(-4.0)
