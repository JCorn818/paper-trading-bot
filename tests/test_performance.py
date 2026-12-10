from datetime import datetime, timezone

import pytest

from bot.execution_costs import CostModel
from bot.performance import reliability_label, scorecard, worst_drawdown_pct
from bot.trading_account import PaperAccount

FREE = CostModel(slippage_bps=0)


def account_with_trades(results):
    """Open and close one share per result; each result is a profit (+) or loss (-)."""
    account = PaperAccount(10_000.0, FREE)
    stamp = datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)

    for i, pnl in enumerate(results):
        account.buy("AAA", 1, 100.0, timestamp=stamp)
        account.sell("AAA", 1, 100.0 + pnl, timestamp=stamp)

    return account


def test_win_rate_averages_and_profit_factor():
    card = scorecard("test", account_with_trades([10, 20, -5, -5]))

    assert card.closed_trades == 4
    assert card.buys == 4
    assert card.win_rate_pct == 50.0
    assert card.avg_win == 15.0
    assert card.avg_loss == -5.0
    assert card.profit_factor == 3.0  # 30 won vs 10 lost
    assert card.expectancy == 5.0
    assert card.realized_pnl == 20.0
    assert card.return_pct == pytest.approx(0.2)


def test_no_losses_or_no_trades_do_not_divide_by_zero():
    winners = scorecard("w", account_with_trades([5, 5]))

    assert winners.profit_factor is None
    assert winners.avg_loss is None
    assert winners.win_rate_pct == 100.0

    empty = scorecard("e", PaperAccount(10_000.0, FREE))

    assert empty.win_rate_pct is None
    assert empty.expectancy is None
    assert empty.trades_per_active_day is None
    assert empty.return_pct == 0.0
    assert empty.worst_drawdown_pct == 0.0


def test_trades_per_active_day_counts_days_with_trades():
    account = PaperAccount(10_000.0, FREE)

    for day in (1, 1, 2):
        stamp = datetime(2026, 12, day, 15, 0, tzinfo=timezone.utc)
        account.buy("AAA", 1, 10.0, timestamp=stamp)

    card = scorecard("x", account)

    assert card.active_days == 2
    assert card.trades_per_active_day == 1.5


def test_drawdown():
    assert worst_drawdown_pct([100, 120, 90, 110]) == 25.0
    assert worst_drawdown_pct([100, 101, 102]) == 0.0
    assert worst_drawdown_pct([]) == 0.0

    account = PaperAccount(10_000.0, FREE)
    account.mark({}, "2026-12-01T15:00:00+00:00")
    account.cash = 9_000.0
    account.mark({}, "2026-12-01T16:00:00+00:00")

    assert scorecard("x", account).worst_drawdown_pct == 10.0


def test_benchmark_comparison():
    card = scorecard("x", account_with_trades([100]), benchmark_return_pct=0.4)

    assert card.benchmark_return_pct == 0.4
    assert card.vs_benchmark_pct == pytest.approx(0.6)
    assert scorecard("x", account_with_trades([1])).vs_benchmark_pct is None


def test_reliability_labels_warn_about_small_samples():
    assert "Too early" in reliability_label(5)
    assert "Weak" in reliability_label(30)
    assert "Moderate" in reliability_label(100)
