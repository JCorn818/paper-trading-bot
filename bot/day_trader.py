"""Constant paper day trading across the whole US market.

    python -m bot.day_trader

What it does, all day while the market is open:
  1. Scans every US-listed stock (about 5,000) for names that are rising on
     unusually heavy volume, filtered for liquidity, and refreshes that scan
     every 10 minutes.
  2. Every cycle (default 60 seconds), takes the top few, checks 5-minute
     candles with your strategy, and buys and sells through the risk limits.
  3. Trades as often as the signals appear (no daily trade-count cap by
     default), and closes everything shortly before the closing bell.
It sleeps overnight and on weekends, saves the paper account after every
cycle, and keeps a lock so the dashboard knows it is running.

Paper money only. It needs a computer that stays on and connected.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from datetime import datetime
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
import sys
import time

from bot.auto_trader import AutoTrader, AutoTraderConfig, CycleReport
from bot.candle_source import BatchCandleSource, get_candles_batch
from bot.execution_costs import CostModel
from bot.experiment import (
    Experiment,
    cap_comparison_arms,
    strategy_comparison_arms,
)
from bot.instance_lock import InstanceLock, LockHeldError
from bot.market_hours import is_market_open, seconds_until_open
from bot.market_screener import ScreenerCache, ScreenerConfig
from bot.risk_limits import RiskLimits
from bot.strategy_adapters import list_strategies
from bot.symbol_directory import load_symbols
from bot.trading_account import MARKET_TZ, AccountFileError, PaperAccount, utc_now

DATA_DIR = Path("data")
DEFAULT_ACCOUNT_PATH = DATA_DIR / "paper_account.json"
LOCK_PATH = DATA_DIR / "auto_trader.lock"
SYMBOL_CACHE_PATH = DATA_DIR / "symbols.json"
EXPERIMENTS_DIR = DATA_DIR / "experiments"


def experiment_dir(mode: str) -> Path:
    """Where a side-by-side experiment keeps its accounts ('cap' or 'strategies')."""
    return EXPERIMENTS_DIR / mode


def experiment_lock_path(mode: str) -> Path:
    return experiment_dir(mode) / "runner.lock"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Constant paper day trading across the whole US market (simulated trades only)"
    )
    p.add_argument("--account", type=Path, default=DEFAULT_ACCOUNT_PATH)
    p.add_argument("--starting-cash", type=float, default=10_000.0)
    p.add_argument("--strategy", default="ma_crossover", choices=list_strategies())
    p.add_argument("--interval", default="5m", choices=["1m", "5m", "15m", "30m", "60m"])
    p.add_argument("--period", default="5d", help="candle history window (default 5d)")
    p.add_argument("--cycle-seconds", type=int, default=60)
    p.add_argument("--top-n", type=int, default=15, help="how many screened stocks to watch for entries")
    p.add_argument("--scan-minutes", type=float, default=10.0, help="how often to re-scan the whole market")

    s = p.add_argument_group("screener")
    s.add_argument("--min-price", type=float, default=1.0)
    s.add_argument("--max-price", type=float, default=None)
    s.add_argument("--min-avg-volume", type=float, default=300_000)
    s.add_argument("--min-dollar-volume", type=float, default=2_000_000)
    s.add_argument("--min-rvol", type=float, default=1.0)
    s.add_argument("--include-etfs", action="store_true")

    r = p.add_argument_group("risk (percent values are whole numbers, e.g. 3 = 3%)")
    r.add_argument("--max-trades-per-day", type=int, default=None, help="default: unlimited")
    r.add_argument("--max-trade-value", type=float, default=1_000.0)
    r.add_argument("--max-position-pct", type=float, default=10.0)
    r.add_argument("--max-open", type=int, default=8)
    r.add_argument("--cash-reserve-pct", type=float, default=10.0)
    r.add_argument("--max-daily-loss-pct", type=float, default=5.0)
    r.add_argument("--stop-loss-pct", type=float, default=3.0)
    r.add_argument("--take-profit-pct", type=float, default=6.0, help="0 turns it off")
    r.add_argument("--flatten-minutes", type=int, default=10, help="close everything this many minutes before the close; 0 = hold overnight")
    r.add_argument("--cooldown-minutes", type=float, default=5.0, help="wait before re-buying a stock just sold")

    c = p.add_argument_group("costs")
    c.add_argument("--commission-per-trade", type=float, default=0.0)
    c.add_argument("--commission-per-share", type=float, default=0.0)
    c.add_argument("--base-slippage-bps", type=float, default=5.0, help="used when the screener has no estimate")

    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--compare-cap", type=int, metavar="N", default=None,
                      help="run TWO accounts side by side on identical data: unlimited trades vs capped at N per day")
    mode.add_argument("--compare-strategies", action="store_true",
                      help="run one account per strategy side by side on identical data")

    p.add_argument("--ai", action="store_true", help="let Claude veto bearish buys (needs ANTHROPIC_API_KEY; costs money per call)")
    p.add_argument("--ignore-hours", action="store_true", help="run even when the market is closed (testing only)")
    p.add_argument("--log-file", type=Path, default=None,
                   help="also write everything it prints to this file (kept to about 15 MB in total)")
    return p


def build_limits(args) -> RiskLimits:
    return RiskLimits(
        max_trade_value=args.max_trade_value,
        max_position_pct=args.max_position_pct / 100,
        max_open_positions=args.max_open,
        min_cash_reserve_pct=args.cash_reserve_pct / 100,
        max_daily_loss_pct=args.max_daily_loss_pct / 100,
        max_trades_per_day=args.max_trades_per_day,
        stop_loss_pct=args.stop_loss_pct / 100,
        take_profit_pct=(args.take_profit_pct / 100) if args.take_profit_pct > 0 else None,
    )


def format_cycle(report: CycleReport) -> str:
    local = datetime.fromisoformat(report.timestamp).astimezone(MARKET_TZ)
    traded = [a for a in report.actions if a.action in {"BUY", "SELL"}]
    waiting = len(report.actions) - len(traded)
    head = (
        f"[{local:%a %H:%M:%S} ET] equity ${report.equity:,.2f}  cash ${report.cash:,.2f}  "
        f"trades {len(traded)}  other {waiting}"
    )
    lines = [head]

    if report.halted_reason:
        lines.append(f"    !! {report.halted_reason}")

    if report.closing_window:
        lines.append("    closing window: flattening positions, no new buys")

    for a in traded:
        lines.append(f"    {a.action:<4} {a.symbol:<6} x{a.shares} @ ${a.price:,.4f}  ({a.signal}) {a.reason}")

    for symbol, error in report.errors.items():
        lines.append(f"    data problem {symbol}: {error}")

    return "\n".join(lines)


def format_experiment(experiment, reports) -> str:
    blocks = []

    for arm in experiment.arms:
        text = format_cycle(reports[arm.name]).replace("\n", "\n    ")
        blocks.append(f"  <{arm.label}>\n  {text}")

    return "\n".join(blocks)


def run(
    args,
    *,
    now_fn: Callable[[], datetime] = utc_now,
    sleep_fn: Callable[[float], None] = time.sleep,
    out: Callable[[str], None] = print,
    symbols_provider: Callable[[], list[str]] | None = None,
    batch_downloader: Callable | None = None,
    analyst=None,
    max_cycles: int | None = None,
) -> int:
    experiment_mode = (
        "cap" if args.compare_cap is not None
        else "strategies" if args.compare_strategies
        else None
    )

    try:
        limits = build_limits(args)
        screener_config = ScreenerConfig(
            min_price=args.min_price,
            max_price=args.max_price,
            min_avg_volume=args.min_avg_volume,
            min_avg_dollar_volume=args.min_dollar_volume,
            min_rvol=args.min_rvol,
            include_etfs=args.include_etfs,
            refresh_seconds=args.scan_minutes * 60,
        )
        cost_model = CostModel(
            commission_per_trade=args.commission_per_trade,
            commission_per_share=args.commission_per_share,
            slippage_bps=args.base_slippage_bps,
        )
        config = AutoTraderConfig(
            strategy=args.strategy,
            interval=args.interval,
            period=args.period,
            use_ai=args.ai,
            flatten_minutes_before_close=args.flatten_minutes or None,
            reentry_cooldown_minutes=args.cooldown_minutes,
        )
        account = None

        if experiment_mode is None:
            account = PaperAccount.load_or_create(args.account, args.starting_cash)
            account.cost_model = cost_model
    except AccountFileError as exc:
        out(f"Cannot read {args.account}: {exc}")
        return 1
    except ValueError as exc:
        out(f"Invalid setting: {exc}")
        return 1

    if symbols_provider is None:
        def symbols_provider() -> list[str]:
            listed = load_symbols(SYMBOL_CACHE_PATH, include_etfs=args.include_etfs)
            return [item.symbol for item in listed]

    if experiment_mode is not None:
        lock_path = experiment_lock_path(experiment_mode)
    elif args.account == DEFAULT_ACCOUNT_PATH:
        lock_path = LOCK_PATH
    else:
        lock_path = args.account.with_suffix(".lock")

    lock = InstanceLock(lock_path)

    def fetch_many(symbols, period, interval):
        lock.beat(now_fn())  # a long market scan must not look like a crash
        return get_candles_batch(symbols, period, interval, batch_downloader)

    screener = ScreenerCache(screener_config, symbols_provider, fetch_many, now_fn)
    candle_source = BatchCandleSource(downloader=batch_downloader)
    trader = None
    experiment = None

    try:
        if experiment_mode is None:
            trader = AutoTrader(
                account,
                limits=limits,
                config=config,
                candle_fetcher=candle_source,
                analyst=analyst,
                store_path=args.account,
                now_fn=now_fn,
                slippage_fn=screener.slippage_for,
            )
        else:
            arms = (
                cap_comparison_arms(limits, config, args.compare_cap)
                if experiment_mode == "cap"
                else strategy_comparison_arms(limits, config)
            )
            experiment = Experiment(
                experiment_dir(experiment_mode),
                arms,
                starting_cash=args.starting_cash,
                cost_model=cost_model,
                candle_source=candle_source,
                slippage_fn=screener.slippage_for,
                now_fn=now_fn,
            )
    except AccountFileError as exc:
        out(f"Cannot read the saved accounts: {exc}")
        return 1
    except ValueError as exc:
        out(f"Invalid setting: {exc}")
        return 1

    try:
        lock.acquire(now_fn())
    except LockHeldError as exc:
        out(str(exc))
        return 1

    if experiment is None:
        out(
            f"Day trader started: strategy={args.strategy}, {args.interval} candles, "
            f"every {args.cycle_seconds}s, trades/day="
            f"{'unlimited' if args.max_trades_per_day is None else args.max_trades_per_day}. "
            "Paper money only. Press Ctrl+C to stop."
        )
    else:
        names = ", ".join(arm.label for arm in experiment.arms)
        out(
            f"Side-by-side experiment started ({names}); {args.interval} candles, "
            f"every {args.cycle_seconds}s. All accounts see identical data. "
            "Paper money only. Press Ctrl+C to stop."
        )

    cycles = 0
    errors_in_a_row = 0
    announced_closed = False

    try:
        while max_cycles is None or cycles < max_cycles:
            now = now_fn()
            lock.beat(now)

            if args.ignore_hours or is_market_open(now):
                announced_closed = False

                try:
                    first_scan = screener.report is None
                    candidates = screener.candidates(args.top_n)

                    if first_scan:
                        rep = screener.report
                        out(
                            f"Scanned {rep.symbols_requested} symbols ({rep.symbols_with_data} with data): "
                            f"{len(rep.results)} passed the filters."
                        )

                    if experiment is None:
                        out(format_cycle(trader.run_cycle(candidates)))
                    else:
                        out(format_experiment(experiment, experiment.run_cycle(candidates)))
                    errors_in_a_row = 0
                except Exception as exc:
                    errors_in_a_row += 1
                    out(f"Cycle failed ({errors_in_a_row} in a row): {type(exc).__name__}: {exc}")

                pause = args.cycle_seconds * min(2 ** max(errors_in_a_row - 1, 0), 8)
            else:
                if not announced_closed:
                    wait_h = seconds_until_open(now) / 3600
                    out(f"Market closed. Next open in about {wait_h:.1f} hours. Waiting...")
                    announced_closed = True

                pause = 30.0

            cycles += 1

            if max_cycles is not None and cycles >= max_cycles:
                break

            remaining = pause

            while remaining > 0:  # sleep in short slices so the lock keeps beating
                step = min(30.0, remaining)
                sleep_fn(step)
                remaining -= step
                lock.beat(now_fn())
    except KeyboardInterrupt:
        out("Stopped.")
    finally:
        lock.release()

    return 0


def make_file_logger(path: Path) -> Callable[[str], None]:
    """A print-like function that also appends timestamped lines to a rotating log file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger(f"day_trader.{path}")
    logger.setLevel(logging.INFO)
    logger.propagate = False

    if not logger.handlers:
        handler = RotatingFileHandler(path, maxBytes=5_000_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        logger.addHandler(handler)

    def out(message: str) -> None:
        print(message, flush=True)

        for line in str(message).splitlines():
            logger.info(line)

    return out


def main(argv=None, **kwargs) -> int:
    args = build_parser().parse_args(argv)

    if args.log_file is not None and "out" not in kwargs:
        kwargs["out"] = make_file_logger(args.log_file)

    return run(args, **kwargs)


if __name__ == "__main__":
    raise SystemExit(main())
