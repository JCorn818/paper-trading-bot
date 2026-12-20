from datetime import datetime, timedelta, timezone
import os
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from bot.day_trader import build_limits, build_parser, format_cycle, main
from bot.instance_lock import lock_holder
from bot.trading_account import PaperAccount

NY = ZoneInfo("America/New_York")


def frame_for(symbols, interval, last_start, closes):
    """A yfinance-style multi-ticker frame for the given symbols."""
    step = timedelta(days=1) if interval == "1d" else timedelta(minutes=5)
    index = pd.DatetimeIndex([last_start - step * (len(closes) - 1 - i) for i in range(len(closes))])
    columns = {}

    for symbol in symbols:
        volumes = [1_000_000] * (len(closes) - 1) + [2_000_000]

        for field, series in (
            ("Open", closes),
            ("High", [c + 0.1 for c in closes]),
            ("Low", [c - 0.1 for c in closes]),
            ("Close", closes),
            ("Volume", volumes),
        ):
            columns[(symbol, field)] = series

    return pd.DataFrame(columns, index=index)


class Clock:
    def __init__(self, start):
        self.now = start

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)


def make_downloader(now):
    daily_closes = [10.0] * 21 + [11.5]  # up 15% today on 2x volume
    intraday_closes = [10.0] * 25 + [12.0]  # 5-minute average crossover on the last candle

    def downloader(tickers, period, interval):
        if interval == "1d":
            return frame_for(tickers, "1d", now.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None), daily_closes)

        last_finished = now.replace(second=0, microsecond=0) - timedelta(minutes=5)
        last_finished -= timedelta(minutes=last_finished.minute % 5)
        return frame_for(tickers, "5m", last_finished.astimezone(NY), intraday_closes)

    return downloader


def args_for(tmp_path, *extra):
    return build_parser().parse_args(["--account", str(tmp_path / "acct.json"), *extra])


def test_defaults_are_unlimited_trades_and_flatten_before_close():
    args = build_parser().parse_args([])
    limits = build_limits(args)

    assert limits.max_trades_per_day is None
    assert args.flatten_minutes == 10
    assert args.interval == "5m"


def test_trades_through_the_whole_pipeline_and_saves(tmp_path):
    start = datetime(2026, 12, 1, 11, 0, tzinfo=NY)  # open market
    clock = Clock(start)
    output = []
    code = main(
        ["--account", str(tmp_path / "acct.json"), "--flatten-minutes", "0", "--cycle-seconds", "60"],
        now_fn=clock,
        sleep_fn=clock.sleep,
        out=output.append,
        symbols_provider=lambda: ["AAA", "BBB", "CCC"],
        batch_downloader=make_downloader(start),
        max_cycles=2,
    )
    account = PaperAccount.load(tmp_path / "acct.json")

    assert code == 0
    assert account.positions, "\n".join(output)  # it bought something
    assert any(t.side == "BUY" for t in account.trades)
    assert any("Scanned 3 symbols" in line for line in output)
    assert not (tmp_path / "acct.lock").exists()  # lock released on exit
    # Screener slippage (5-25 bps tier) was used, not the plain default.
    assert account.trades[0].fill_price > account.trades[0].reference_price


def test_closed_market_waits_and_trades_nothing(tmp_path):
    saturday = datetime(2026, 12, 5, 11, 0, tzinfo=NY)
    clock = Clock(saturday)
    output = []
    main(
        ["--account", str(tmp_path / "acct.json")],
        now_fn=clock,
        sleep_fn=clock.sleep,
        out=output.append,
        symbols_provider=lambda: ["AAA"],
        batch_downloader=make_downloader(saturday),
        max_cycles=3,
    )

    assert any("Market closed" in line for line in output)
    assert not (tmp_path / "acct.json").exists()  # nothing was saved: no cycle ran


def test_a_second_runner_on_the_same_account_is_refused(tmp_path):
    start = datetime(2026, 12, 1, 11, 0, tzinfo=NY)
    lock_path = tmp_path / "acct.lock"
    lock_path.write_text(
        '{"pid": %d, "started": "x", "beat": "%s"}'
        % (os.getppid(), start.astimezone(timezone.utc).isoformat())
    )
    output = []
    code = main(
        ["--account", str(tmp_path / "acct.json")],
        now_fn=Clock(start),
        sleep_fn=lambda s: None,
        out=output.append,
        symbols_provider=lambda: ["AAA"],
        batch_downloader=make_downloader(start),
        max_cycles=1,
    )

    assert code == 1
    assert "already running" in output[0]


def test_cycle_errors_are_reported_and_the_loop_continues(tmp_path):
    start = datetime(2026, 12, 1, 11, 0, tzinfo=NY)
    clock = Clock(start)
    output = []

    def broken_provider():
        raise RuntimeError("symbol list unavailable")

    code = main(
        ["--account", str(tmp_path / "acct.json")],
        now_fn=clock,
        sleep_fn=clock.sleep,
        out=output.append,
        symbols_provider=broken_provider,
        batch_downloader=make_downloader(start),
        max_cycles=3,
    )

    assert code == 0
    assert sum("Cycle failed" in line for line in output) == 3


def test_invalid_settings_and_corrupt_account_return_errors(tmp_path):
    output = []
    code = main(["--account", str(tmp_path / "a.json"), "--stop-loss-pct", "0"], out=output.append, max_cycles=0)

    assert code == 1 and "Invalid setting" in output[0]

    bad = tmp_path / "bad.json"
    bad.write_text("nope")
    output = []

    assert main(["--account", str(bad)], out=output.append, max_cycles=0) == 1
    assert "Cannot read" in output[0]


# ---------------------- side-by-side experiment mode ----------------------

import bot.day_trader as day_trader_module
from bot.trading_account import PaperAccount as _PaperAccount


def run_experiment(tmp_path, *extra, cycles=3, start=None):
    start = start or datetime(2026, 12, 1, 11, 0, tzinfo=NY)
    clock = Clock(start)
    output = []
    original = day_trader_module.EXPERIMENTS_DIR
    day_trader_module.EXPERIMENTS_DIR = tmp_path / "experiments"

    try:
        code = main(
            ["--flatten-minutes", "0", *extra],
            now_fn=clock,
            sleep_fn=clock.sleep,
            out=output.append,
            symbols_provider=lambda: ["AAA", "BBB", "CCC", "SPY"],
            batch_downloader=make_downloader(start),
            max_cycles=cycles,
        )
    finally:
        day_trader_module.EXPERIMENTS_DIR = original

    return code, output


def test_compare_cap_runs_two_accounts_on_the_same_data(tmp_path):
    code, output = run_experiment(tmp_path, "--compare-cap", "1")
    folder = tmp_path / "experiments" / "cap"
    unlimited = _PaperAccount.load(folder / "unlimited.json")
    capped = _PaperAccount.load(folder / "capped.json")

    assert code == 0
    assert any("Side-by-side experiment started" in line for line in output)
    assert any("<Unlimited trades>" in line for line in output)
    assert any("<Capped at 1 trades/day>" in line for line in output)
    assert len(unlimited.trades) > len(capped.trades) >= 1
    assert (folder / "meta.json").exists()
    assert not (folder / "runner.lock").exists()  # released on exit


def test_compare_strategies_creates_one_account_per_strategy(tmp_path):
    code, output = run_experiment(tmp_path, "--compare-strategies", cycles=2)
    folder = tmp_path / "experiments" / "strategies"

    assert code == 0
    assert {p.stem for p in folder.glob("*.json")} == {"meta", "ma-crossover", "breakout", "candlestick"}


def test_experiment_modes_are_mutually_exclusive():
    with pytest.raises(SystemExit):
        build_parser().parse_args(["--compare-cap", "5", "--compare-strategies"])


def test_invalid_cap_is_reported(tmp_path):
    code, output = run_experiment(tmp_path, "--compare-cap", "0", cycles=1)

    assert code == 1
    assert "Invalid setting" in output[0]


def test_corrupt_experiment_account_is_reported(tmp_path):
    folder = tmp_path / "experiments" / "cap"
    folder.mkdir(parents=True)
    (folder / "capped.json").write_text("nope")
    code, output = run_experiment(tmp_path, "--compare-cap", "5", cycles=1)

    assert code == 1
    assert "Cannot read the saved accounts" in output[0]


def test_log_file_receives_the_same_lines_and_is_created(tmp_path):
    from bot.day_trader import make_file_logger

    log = tmp_path / "logs" / "day_trader.log"
    out = make_file_logger(log)
    out("first line")
    out("two\nlines")

    text = log.read_text(encoding="utf-8")

    assert "first line" in text and "two" in text and "lines" in text
    assert len(text.splitlines()) == 3  # each line timestamped separately


def test_log_file_option_is_wired_into_main(tmp_path):
    log = tmp_path / "run.log"
    start = datetime(2026, 12, 5, 11, 0, tzinfo=NY)  # Saturday: market closed
    clock = Clock(start)
    code = main(
        ["--account", str(tmp_path / "a.json"), "--log-file", str(log)],
        now_fn=clock,
        sleep_fn=clock.sleep,
        symbols_provider=lambda: ["AAA"],
        batch_downloader=make_downloader(start),
        max_cycles=1,
    )

    assert code == 0
    assert "Market closed" in log.read_text(encoding="utf-8")
