from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from bot.account_display import comparison_curve, scorecard_frame
from bot.auto_trader import AutoTraderConfig
from bot.execution_costs import CostModel
from bot.experiment import (
    ArmSpec,
    Experiment,
    SnapshotCandleSource,
    cap_comparison_arms,
    strategy_comparison_arms,
)
from bot.intraday_data import IntradayCandle
from bot.risk_limits import RiskLimits
from bot.trading_account import PaperAccount

NY = ZoneInfo("America/New_York")
FIRST_DAY = datetime(2026, 6, 1, tzinfo=NY)
NOW = datetime(2026, 12, 1, 22, 0, tzinfo=timezone.utc)  # after the close

BUY_CLOSES = [100.0] * 25 + [130.0]
QUIET = [100.0] * 26


def daily(closes):
    return [
        IntradayCandle(FIRST_DAY + timedelta(days=i), c, c + 0.5, c - 0.5, c, 1000)
        for i, c in enumerate(closes)
    ]


class Source:
    """A fake candle source that counts how often it is asked for each symbol."""

    def __init__(self, data):
        self.data = data
        self.calls = []

    def __call__(self, symbol, period, interval):
        self.calls.append(symbol)

        if symbol not in self.data:
            raise ValueError(f"no data for {symbol}")

        return self.data[symbol]


LIMITS = RiskLimits(max_position_pct=0.3, min_cash_reserve_pct=0.0, max_trade_value=1_000.0)
CONFIG = AutoTraderConfig()


def make(tmp_path, source, cap=1, **kwargs):
    return Experiment(
        tmp_path / "exp",
        cap_comparison_arms(LIMITS, CONFIG, cap),
        starting_cash=10_000.0,
        cost_model=CostModel(slippage_bps=0),
        candle_source=source,
        now_fn=lambda: NOW,
        **kwargs,
    )


def test_cap_arms_differ_only_in_the_cap():
    arms = cap_comparison_arms(LIMITS, CONFIG, 7)

    assert arms[0].limits.max_trades_per_day is None
    assert arms[1].limits.max_trades_per_day == 7
    assert arms[0].config == arms[1].config
    assert arms[0].limits.stop_loss_pct == arms[1].limits.stop_loss_pct

    with pytest.raises(ValueError):
        cap_comparison_arms(LIMITS, CONFIG, 0)


def test_strategy_arms_use_every_strategy_uncapped():
    arms = strategy_comparison_arms(LIMITS, CONFIG)

    assert {a.config.strategy for a in arms} == {"ma_crossover", "breakout", "candlestick"}
    assert all(a.limits.max_trades_per_day is None for a in arms)
    assert len({a.name for a in arms}) == 3


def test_the_cap_actually_changes_what_each_account_does(tmp_path):
    source = Source({s: daily(BUY_CLOSES) for s in ("AAA", "BBB", "CCC")} | {"SPY": daily(QUIET)})
    experiment = make(tmp_path, source, cap=1)
    reports = experiment.run_cycle(["AAA", "BBB", "CCC"])

    unlimited = experiment.accounts["unlimited"]
    capped = experiment.accounts["capped"]

    assert len(unlimited.positions) == 3
    assert len(capped.positions) == 1
    assert any("trade-count" in a.reason for a in reports["capped"].actions)


def test_every_account_sees_identical_data_and_the_data_is_fetched_once(tmp_path):
    source = Source({"AAA": daily(BUY_CLOSES), "SPY": daily(QUIET)})
    experiment = make(tmp_path, source)
    experiment.run_cycle(["AAA"])

    assert sorted(source.calls) == ["AAA", "SPY"]  # once each, not once per account
    a = experiment.accounts["unlimited"].equity_history[-1]["timestamp"]
    b = experiment.accounts["capped"].equity_history[-1]["timestamp"]

    assert a == b  # same clock for both


def test_held_symbols_are_fetched_even_if_not_on_the_watch_list(tmp_path):
    source = Source({"AAA": daily(QUIET), "OLD": daily(QUIET), "SPY": daily(QUIET)})
    experiment = make(tmp_path, source)
    experiment.accounts["capped"].buy("OLD", 1, 100.0)
    experiment.run_cycle(["AAA"])

    assert "OLD" in source.calls


def test_benchmark_return_and_scorecards(tmp_path):
    data = {"AAA": daily(QUIET), "SPY": daily([100.0] * 26)}
    source = Source(data)
    experiment = make(tmp_path, source)
    experiment.run_cycle(["AAA"])

    assert experiment.benchmark_return_pct() is None  # needs two points

    data["SPY"] = daily([100.0] * 25 + [102.0])
    experiment.now_fn = lambda: NOW + timedelta(minutes=5)  # time moves on
    experiment.run_cycle(["AAA"])

    assert experiment.benchmark_return_pct() == pytest.approx(2.0)

    cards = experiment.scorecards()

    assert [c.name for c in cards] == ["Unlimited trades", "Capped at 1 trades/day"]
    assert cards[0].benchmark_return_pct == 2.0

    frame = scorecard_frame(cards)

    assert list(frame.columns) == ["Unlimited trades", "Capped at 1 trades/day"]
    assert "Buy-and-hold SPY (%)" in frame.index

    curve = comparison_curve(experiment)

    assert "Buy-and-hold SPY" in curve.columns
    assert len(curve) == 2
    assert curve["Buy-and-hold SPY"].iloc[-1] == pytest.approx(10_200.0)


def test_state_survives_a_restart(tmp_path):
    source = Source({"AAA": daily(BUY_CLOSES), "SPY": daily(QUIET)})
    first = make(tmp_path, source)
    first.run_cycle(["AAA"])

    again = make(tmp_path, source)

    assert set(again.accounts["unlimited"].positions) == {"AAA"}
    assert len(again.meta["benchmark"]) == 1

    again.run_cycle(["AAA"])  # same candle: must not buy twice

    assert again.accounts["unlimited"].positions["AAA"].shares == first.accounts["unlimited"].positions["AAA"].shares


def test_one_failing_account_does_not_stop_the_others(tmp_path):
    source = Source({"AAA": daily(BUY_CLOSES), "SPY": daily(QUIET)})
    experiment = make(tmp_path, source)
    capped = experiment.accounts["capped"]

    def explode(*args, **kwargs):
        raise RuntimeError("bug in one account")

    capped.begin_day = explode
    reports = experiment.run_cycle(["AAA"])

    assert "cycle" in reports["capped"].errors
    assert experiment.accounts["unlimited"].positions  # the other still traded


def test_reset_clears_accounts_and_benchmark(tmp_path):
    source = Source({"AAA": daily(BUY_CLOSES), "SPY": daily(QUIET)})
    experiment = make(tmp_path, source)
    experiment.run_cycle(["AAA"])
    experiment.reset(5_000.0)

    assert all(a.cash == 5_000.0 and not a.positions for a in experiment.accounts.values())
    assert experiment.meta["benchmark"] == []
    assert PaperAccount.load(tmp_path / "exp" / "capped.json").cash == 5_000.0


def test_validation(tmp_path):
    source = Source({})

    with pytest.raises(ValueError, match="at least one"):
        Experiment(tmp_path, [], candle_source=source)

    arm = ArmSpec("same", "A", LIMITS, CONFIG)

    with pytest.raises(ValueError, match="unique"):
        Experiment(tmp_path, [arm, arm], candle_source=source)

    other = ArmSpec("other", "B", LIMITS, AutoTraderConfig(interval="5m", period="5d"))

    with pytest.raises(ValueError, match="same candle"):
        Experiment(tmp_path, [arm, other], candle_source=source)

    with pytest.raises(ValueError, match="Arm names"):
        ArmSpec("Bad Name!", "x", LIMITS, CONFIG)


def test_snapshot_serves_the_same_data_and_remembers_errors():
    source = Source({"AAA": daily(QUIET)})
    snapshot = SnapshotCandleSource(source)
    snapshot.refresh(["aaa", "gone"], "1y", "1d")

    assert snapshot("AAA", "1y", "1d") == snapshot("aaa", "1y", "1d")
    assert source.calls == ["AAA", "GONE"]
    assert snapshot.last_price("AAA") == 100.0

    with pytest.raises(ValueError, match="no data for GONE"):
        snapshot("GONE", "1y", "1d")

    with pytest.raises(ValueError, match="not part of"):
        snapshot("OTHER", "1y", "1d")
