from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from bot.ai_analysis import ClaudeAnalyst
from bot.auto_trader import (
    AutoTrader,
    AutoTraderConfig,
    select_candidates,
)
from bot.execution_costs import CostModel
from bot.intraday_data import IntradayCandle
from bot.risk_limits import RiskLimits
from bot.trading_account import PaperAccount

NY = ZoneInfo("America/New_York")
FIRST_DAY = datetime(2026, 6, 1, tzinfo=NY)  # a Monday, midnight New York
NOW = datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)  # after the close


def daily(closes, start=FIRST_DAY):
    return [
        IntradayCandle(start + timedelta(days=i), c, c + 0.5, c - 0.5, c, 1000)
        for i, c in enumerate(closes)
    ]


# 25 flat days then a jump: the 10/20 average crossover fires BUY on the last candle.
BUY_CLOSES = [100.0] * 25 + [130.0]
SELL_CLOSES = [100.0] * 25 + [70.0]
QUIET_CLOSES = [100.0] * 26


def make_trader(data, limits=None, config=None, analyst=None, account=None, store=None):
    fetch_log = []

    def fetcher(symbol, period, interval):
        fetch_log.append(symbol)

        if symbol not in data:
            raise ValueError(f"no data for {symbol}")

        return data[symbol]

    account = account or PaperAccount(10_000.0, CostModel(slippage_bps=0))
    trader = AutoTrader(
        account,
        limits=limits or RiskLimits(max_position_pct=0.5, min_cash_reserve_pct=0.0),
        config=config or AutoTraderConfig(),
        candle_fetcher=fetcher,
        analyst=analyst,
        store_path=store,
        now_fn=lambda: NOW,
    )
    trader.fetch_log = fetch_log
    return trader


def test_buy_signal_opens_a_sized_position():
    trader = make_trader({"AAPL": daily(BUY_CLOSES)})
    report = trader.run_cycle(["aapl"])
    action = report.actions[0]

    assert action.action == "BUY"
    assert action.shares == 7  # $1,000 max trade at $130 => 7 shares
    assert trader.account.positions["AAPL"].shares == 7
    assert report.trades_made == 1
    assert report.equity == pytest.approx(10_000.0)


def test_same_candle_is_not_traded_twice():
    trader = make_trader({"AAPL": daily(BUY_CLOSES)})
    trader.run_cycle(["AAPL"])
    second = trader.run_cycle(["AAPL"])

    assert second.actions[0].action == "SKIP"
    assert "No new finished candle" in second.actions[0].reason
    assert trader.account.positions["AAPL"].shares == 7  # unchanged
    assert len(trader.account.trades) == 1


def test_still_forming_candle_is_ignored():
    # "Now" is mid-session on the last candle's day, so that candle is not finished.
    candles = daily(BUY_CLOSES)
    last_day = candles[-1].timestamp
    midday = datetime(last_day.year, last_day.month, last_day.day, 12, 0, tzinfo=NY)
    trader = make_trader({"AAPL": candles})
    trader.now_fn = lambda: midday
    report = trader.run_cycle(["AAPL"])

    # Without the unfinished candle there is no crossover yet.
    assert report.actions[0].action == "HOLD"
    assert trader.account.positions == {}


def test_sell_signal_closes_a_held_position():
    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    account.buy("AAPL", 5, 100.0)
    trader = make_trader({"AAPL": daily(SELL_CLOSES)}, account=account)
    report = trader.run_cycle(["AAPL"])

    assert report.actions[0].action == "SELL"
    assert "AAPL" not in account.positions
    assert account.realized_pnl == pytest.approx(-150.0)


def test_stop_loss_exit_runs_before_strategy_and_for_unlisted_holdings():
    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    account.buy("OLD", 10, 100.0)
    # OLD is not on the watch list, but is held, so it is still tracked.
    trader = make_trader(
        {"OLD": daily([100.0] * 25 + [90.0]), "AAPL": daily(QUIET_CLOSES)},
        account=account,
    )
    report = trader.run_cycle(["AAPL"])
    sells = [a for a in report.actions if a.action == "SELL"]

    assert [s.symbol for s in sells] == ["OLD"]
    assert sells[0].signal == "STOP_LOSS"
    assert "OLD" not in account.positions
    assert "OLD" in trader.fetch_log


def test_buy_outside_watch_list_is_not_allowed_for_held_symbols():
    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    account.buy("OLD", 1, 100.0)
    # Take-profit is off so the +30% jump does not trigger an exit instead.
    trader = make_trader(
        {"OLD": daily(BUY_CLOSES)},
        account=account,
        limits=RiskLimits(take_profit_pct=None),
    )
    report = trader.run_cycle([])

    assert report.actions[0].action == "HOLD"
    assert account.positions["OLD"].shares == 1


def test_risk_limits_can_reject_a_buy():
    trader = make_trader(
        {"AAPL": daily(BUY_CLOSES)},
        limits=RiskLimits(max_trade_value=100.0),  # cannot afford one $130 share
    )
    report = trader.run_cycle(["AAPL"])

    assert report.actions[0].action == "SKIP"
    assert "max trade value" in report.actions[0].reason
    assert trader.account.trades == []


def test_daily_loss_halt_blocks_buys_and_is_reported():
    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    account.begin_day(11_000.0, datetime(2026, 12, 1, tzinfo=NY).date())  # now ~9% down
    trader = make_trader({"AAPL": daily(BUY_CLOSES)}, account=account)
    report = trader.run_cycle(["AAPL"])

    assert report.halted_reason and "Daily loss" in report.halted_reason
    assert report.actions[0].action == "SKIP"
    assert account.trades == []


def test_data_errors_are_reported_without_stopping_other_symbols():
    trader = make_trader({"AAPL": daily(BUY_CLOSES)})
    report = trader.run_cycle(["BAD", "AAPL"])

    assert "BAD" in report.errors
    assert any(a.symbol == "AAPL" and a.action == "BUY" for a in report.actions)


def test_not_enough_history_is_skipped():
    trader = make_trader({"NEW": daily([100.0] * 5)})
    report = trader.run_cycle(["NEW"])

    assert report.actions[0].action == "SKIP"
    assert "finished candles" in report.actions[0].reason


def test_account_is_saved_after_each_cycle(tmp_path):
    path = tmp_path / "account.json"
    trader = make_trader({"AAPL": daily(BUY_CLOSES)}, store=path)
    trader.run_cycle(["AAPL"])
    reloaded = PaperAccount.load(path)

    assert reloaded.positions["AAPL"].shares == 7
    assert reloaded.last_candle["AAPL"]  # remembers the processed candle
    assert len(reloaded.equity_history) == 1

    # A fresh trader on the reloaded account will not re-buy the same candle.
    again = make_trader({"AAPL": daily(BUY_CLOSES)}, account=reloaded, store=path)
    report = again.run_cycle(["AAPL"])

    assert report.actions[0].action == "SKIP"
    assert reloaded.positions["AAPL"].shares == 7


# ---------------------------- AI review ----------------------------


class FakeClient:
    def __init__(self, text=None, error=None):
        self.text, self.error, self.calls = text, error, 0
        self.messages = self

    def create(self, **kwargs):
        self.calls += 1

        if self.error:
            raise self.error

        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self.text)])


def ai_trader(client):
    return make_trader(
        {"AAPL": daily(BUY_CLOSES)},
        config=AutoTraderConfig(use_ai=True),
        analyst=ClaudeAnalyst(client=client, model="m"),
    )


def test_ai_veto_blocks_the_buy():
    client = FakeClient('{"stance":"BEARISH","confidence":0.9,"summary":"overbought","risks":[]}')
    trader = ai_trader(client)
    report = trader.run_cycle(["AAPL"])

    assert report.actions[0].action == "SKIP"
    assert "AI vetoed" in report.actions[0].reason
    assert trader.account.trades == []
    # A veto is a real decision, so the candle counts as processed.
    assert trader.account.last_candle["AAPL"]


def test_ai_approval_lets_the_buy_through():
    client = FakeClient('{"stance":"BULLISH","confidence":0.8,"summary":"ok","risks":[]}')
    trader = ai_trader(client)
    report = trader.run_cycle(["AAPL"])

    assert report.actions[0].action == "BUY"
    assert "bullish" in report.actions[0].ai_note
    assert client.calls == 1


def test_ai_outage_holds_the_buy_and_retries_the_same_candle_next_cycle():
    broken = FakeClient(error=RuntimeError("network down"))
    trader = ai_trader(broken)
    first = trader.run_cycle(["AAPL"])

    assert first.actions[0].action == "SKIP"
    assert "AI unavailable" in first.actions[0].reason
    assert "AAPL" not in trader.account.last_candle  # not marked processed

    trader.analyst = ClaudeAnalyst(
        client=FakeClient('{"stance":"NEUTRAL","confidence":0.5,"summary":"","risks":[]}')
    )
    second = trader.run_cycle(["AAPL"])

    assert second.actions[0].action == "BUY"


def test_ai_is_only_consulted_for_buys():
    client = FakeClient('{"stance":"BEARISH","confidence":0.9,"summary":"x","risks":[]}')
    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    account.buy("AAPL", 5, 100.0)
    trader = make_trader(
        {"AAPL": daily(SELL_CLOSES)},
        account=account,
        config=AutoTraderConfig(use_ai=True),
        analyst=ClaudeAnalyst(client=client),
    )
    report = trader.run_cycle(["AAPL"])

    assert report.actions[0].action == "SELL"
    assert client.calls == 0


# --------------------------- select_candidates ---------------------------


def fake_scanner(scores):
    def scanner(name):
        ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        return SimpleNamespace(
            results=[SimpleNamespace(symbol=s, score=v) for s, v in ranked]
        )

    return scanner


def test_select_candidates_takes_top_positive_momentum():
    scanner = fake_scanner({"A": 12.0, "B": 8.0, "C": 3.0, "D": -2.0})

    assert select_candidates("u", top_n=2, scanner=scanner) == ["A", "B"]
    assert select_candidates("u", top_n=0, scanner=scanner) == ["A", "B", "C"]
    assert select_candidates("u", top_n=10, min_score=None, scanner=scanner) == ["A", "B", "C", "D"]


# ------------------ day-trading features ------------------

from datetime import timezone as _tz


def five_minute(closes, last_start):
    """5-minute candles whose final candle starts at `last_start`."""
    first = last_start - timedelta(minutes=5 * (len(closes) - 1))
    return [
        IntradayCandle(first + timedelta(minutes=5 * i), c, c + 0.2, c - 0.2, c, 1000)
        for i, c in enumerate(closes)
    ]


MIDDAY = datetime(2026, 12, 1, 12, 0, tzinfo=NY)  # open market
INTRADAY = AutoTraderConfig(interval="5m", period="5d")


def intraday_trader(data, now, config=INTRADAY, **kwargs):
    trader = make_trader(data, config=config, **kwargs)
    trader.now_fn = lambda: now
    return trader


def test_intraday_candles_trade_when_they_finish():
    now = MIDDAY + timedelta(minutes=1)  # the 11:55 candle finished at 12:00
    data = {"AAPL": five_minute(BUY_CLOSES, MIDDAY - timedelta(minutes=5))}
    report = intraday_trader(data, now).run_cycle(["AAPL"])

    assert report.actions[0].action == "BUY"


def test_flatten_window_sells_everything_and_blocks_new_buys():
    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    account.buy("HELD", 5, 100.0)
    near_close = datetime(2026, 12, 1, 15, 55, tzinfo=NY)
    data = {
        "HELD": five_minute([100.0] * 26, near_close - timedelta(minutes=5)),
        "NEW": five_minute(BUY_CLOSES, near_close - timedelta(minutes=5)),
    }
    config = AutoTraderConfig(interval="5m", period="5d", flatten_minutes_before_close=10)
    report = intraday_trader(data, near_close, config=config, account=account).run_cycle(["NEW"])

    assert report.closing_window
    assert "HELD" not in account.positions
    assert "NEW" not in account.positions  # the BUY signal was blocked
    flattened = [a for a in report.actions if a.signal == "FLATTEN"]
    assert [a.symbol for a in flattened] == ["HELD"]
    assert any("Closing window" in a.reason for a in report.actions if a.symbol == "NEW")


def test_flatten_does_nothing_outside_the_closing_window():
    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    account.buy("HELD", 5, 100.0)
    data = {"HELD": five_minute([100.0] * 26, MIDDAY - timedelta(minutes=5))}
    config = AutoTraderConfig(interval="5m", period="5d", flatten_minutes_before_close=10)
    report = intraday_trader(data, MIDDAY + timedelta(minutes=1), config=config, account=account).run_cycle([])

    assert not report.closing_window
    assert "HELD" in account.positions


def test_cooldown_blocks_an_immediate_rebuy_then_allows_it():
    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    sold_at = MIDDAY - timedelta(minutes=2)
    account.buy("AAPL", 1, 100.0, timestamp=sold_at - timedelta(minutes=30))
    account.sell("AAPL", 1, 100.0, timestamp=sold_at)
    data = {"AAPL": five_minute(BUY_CLOSES, MIDDAY - timedelta(minutes=5))}
    config = AutoTraderConfig(interval="5m", period="5d", reentry_cooldown_minutes=5)

    blocked = intraday_trader(data, MIDDAY + timedelta(minutes=1), config=config, account=account).run_cycle(["AAPL"])

    assert blocked.actions[0].action == "SKIP"
    assert "Cooling down" in blocked.actions[0].reason

    account.last_candle.clear()
    allowed = intraday_trader(data, MIDDAY + timedelta(minutes=10), config=config, account=account).run_cycle(["AAPL"])

    assert allowed.actions[0].action == "BUY"


def test_per_symbol_slippage_is_used_for_fills():
    data = {"THIN": daily(BUY_CLOSES)}
    trader = make_trader(data)
    trader.slippage_fn = lambda symbol: 100.0  # 1%
    trader.run_cycle(["THIN"])
    trade = trader.account.trades[0]

    assert trade.fill_price == pytest.approx(trade.reference_price * 1.01)


def test_a_broken_slippage_function_does_not_stop_trading():
    trader = make_trader({"AAPL": daily(BUY_CLOSES)})

    def broken(symbol):
        raise RuntimeError("boom")

    trader.slippage_fn = broken
    report = trader.run_cycle(["AAPL"])

    assert report.actions[0].action == "BUY"


def test_prefetch_hook_is_called_with_every_tracked_symbol():
    calls = []

    class Source:
        def prefetch(self, symbols, period, interval):
            calls.append((list(symbols), period, interval))

        def __call__(self, symbol, period, interval):
            return daily(QUIET_CLOSES)

    account = PaperAccount(10_000.0, CostModel(slippage_bps=0))
    account.buy("HELD", 1, 100.0)
    trader = make_trader({}, account=account)
    trader.candle_fetcher = Source()
    trader.run_cycle(["AAA", "BBB"])

    assert calls == [(["AAA", "BBB", "HELD"], "1y", "1d")]


def test_a_failing_prefetch_falls_back_to_single_fetches():
    class Source:
        def prefetch(self, *args):
            raise RuntimeError("rate limited")

        def __call__(self, symbol, period, interval):
            return daily(BUY_CLOSES)

    trader = make_trader({})
    trader.candle_fetcher = Source()
    report = trader.run_cycle(["AAPL"])

    assert report.actions[0].action == "BUY"
