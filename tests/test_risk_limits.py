from datetime import date

import pytest

from bot.execution_costs import CostModel
from bot.risk_limits import RiskEngine, RiskLimits
from bot.trading_account import PaperAccount

TODAY = date(2026, 12, 1)


def make_account(cash=10_000.0):
    return PaperAccount(cash, CostModel(slippage_bps=0))


def engine(**overrides):
    return RiskEngine(RiskLimits(**overrides))


def test_buy_is_sized_by_the_tightest_limit():
    account = make_account()
    decision = engine(max_trade_value=500.0).size_buy(
        account, "AAPL", 100.0, 10_000.0, TODAY
    )

    assert decision.approved
    assert decision.shares == 5
    assert "max trade value" in decision.reason


def test_position_size_limit_counts_existing_holdings():
    account = make_account()
    account.buy("AAPL", 8, 100.0)  # $800 already held
    decision = engine(max_trade_value=5_000.0, max_position_pct=0.10).size_buy(
        account, "AAPL", 100.0, account.equity({"AAPL": 100.0}), TODAY
    )

    # 10% of ~$10,000 is $1,000, minus $800 held => room for 2 shares.
    assert decision.approved
    assert decision.shares == 2


def test_cash_reserve_blocks_spending_the_last_dollars():
    account = make_account(cash=1_000.0)
    decision = engine(
        max_trade_value=5_000.0,
        max_position_pct=1.0,
        min_cash_reserve_pct=0.5,
    ).size_buy(account, "AAPL", 100.0, 1_000.0, TODAY)

    assert decision.approved
    assert decision.shares == 5  # leaves $500 in cash


def test_rejects_when_no_room():
    account = make_account(cash=100.0)
    decision = engine().size_buy(account, "AAPL", 500.0, 100.0, TODAY)

    assert not decision.approved
    assert decision.shares == 0


def test_max_open_positions():
    account = make_account()
    account.buy("AAA", 1, 10.0)
    account.buy("BBB", 1, 10.0)
    risk = engine(max_open_positions=2)

    blocked = risk.size_buy(account, "CCC", 10.0, 10_000.0, TODAY)
    adding = risk.size_buy(account, "AAA", 10.0, 10_000.0, TODAY)

    assert not blocked.approved and "open positions" in blocked.reason
    assert adding.approved  # adding to an existing position is allowed


def test_daily_loss_limit_stops_buys_but_not_sells():
    account = make_account()
    account.buy("AAPL", 10, 100.0)
    account.begin_day(10_000.0, TODAY)
    risk = engine(max_daily_loss_pct=0.03)

    equity = 9_600.0  # down 4% today
    buy = risk.size_buy(account, "MSFT", 100.0, equity, TODAY)
    sell = risk.check_sell(account, "AAPL")

    assert not buy.approved and "Daily loss" in buy.reason
    assert risk.daily_loss_hit(account, equity)
    assert sell.approved and sell.shares == 10


def test_daily_trade_count_limit():
    account = make_account()
    from datetime import datetime, timezone

    stamp = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)
    account.buy("AAA", 1, 10.0, timestamp=stamp)
    account.buy("BBB", 1, 10.0, timestamp=stamp)

    decision = engine(max_trades_per_day=2).size_buy(
        account, "CCC", 10.0, 10_000.0, TODAY
    )

    assert not decision.approved and "trade-count" in decision.reason


def test_check_sell_requires_a_position_and_caps_shares():
    account = make_account()
    account.buy("AAPL", 5, 10.0)
    risk = engine()

    assert not risk.check_sell(account, "MSFT").approved
    assert risk.check_sell(account, "AAPL", 99).shares == 5
    assert risk.check_sell(account, "aapl", 2).shares == 2


def test_stop_loss_and_take_profit_exits():
    account = make_account()
    account.buy("LOSE", 10, 100.0)
    account.buy("WIN", 10, 100.0)
    account.buy("FLAT", 10, 100.0)
    risk = engine(stop_loss_pct=0.07, take_profit_pct=0.15)

    exits = risk.exit_signals(
        account, {"LOSE": 92.0, "WIN": 116.0, "FLAT": 101.0}
    )
    kinds = {e.symbol: e.kind for e in exits}

    assert kinds == {"LOSE": "STOP_LOSS", "WIN": "TAKE_PROFIT"}


def test_take_profit_can_be_turned_off_and_missing_prices_are_ignored():
    account = make_account()
    account.buy("WIN", 10, 100.0)
    risk = engine(take_profit_pct=None)

    assert risk.exit_signals(account, {"WIN": 200.0}) == []
    assert risk.exit_signals(account, {}) == []


def test_invalid_limits_are_rejected():
    for bad in (
        {"max_trade_value": 0},
        {"max_position_pct": 0},
        {"max_position_pct": 1.5},
        {"max_open_positions": 0},
        {"min_cash_reserve_pct": 1.0},
        {"max_daily_loss_pct": 0},
        {"stop_loss_pct": 1.0},
        {"take_profit_pct": -0.1},
    ):
        with pytest.raises(ValueError):
            RiskLimits(**bad)


def test_unlimited_trades_per_day():
    account = make_account()
    from datetime import datetime, timezone

    stamp = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)

    for i in range(30):
        account.buy("AAA", 1, 1.0, timestamp=stamp)
        account.sell("AAA", 1, 1.0, timestamp=stamp)

    unlimited = RiskEngine(RiskLimits(max_trades_per_day=None))
    capped = RiskEngine(RiskLimits(max_trades_per_day=20))

    assert unlimited.size_buy(account, "BBB", 10.0, 10_000.0, TODAY).approved
    assert not capped.size_buy(account, "BBB", 10.0, 10_000.0, TODAY).approved

    with pytest.raises(ValueError):
        RiskLimits(max_trades_per_day=0)


def test_buy_sizing_accounts_for_a_higher_slippage_estimate():
    account = make_account()
    risk = engine(max_trade_value=1_000.0, max_position_pct=1.0, min_cash_reserve_pct=0.0)

    normal = risk.size_buy(account, "AAA", 10.0, 10_000.0, TODAY)
    costly = risk.size_buy(account, "AAA", 10.0, 10_000.0, TODAY, slippage_bps=1_000)  # 10%

    assert normal.shares == 100
    assert costly.shares == 90  # $11 per share fill -> 90 shares under $1,000
