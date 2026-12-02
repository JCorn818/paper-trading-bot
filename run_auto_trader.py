"""Run the paper auto-trader from a terminal (no dashboard needed).

Examples (from the repo root):
    python -m bot.run_auto_trader --once
    python -m bot.run_auto_trader --universe banks --strategy breakout --once
    python -m bot.run_auto_trader --loop 900          # every 15 minutes
    python -m bot.run_auto_trader --watch AAPL,MSFT --once

It shares the same saved account as the dashboard page
(data/paper_account.json), so you can mix the two. Paper money only.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

from bot.auto_trader import (
    AutoTrader,
    AutoTraderConfig,
    CycleReport,
    select_candidates,
)
from bot.candle_source import SUPPORTED_AUTO_INTERVALS, get_candles
from bot.risk_limits import RiskLimits
from bot.strategy_adapters import list_strategies
from bot.trading_account import AccountFileError, PaperAccount

DEFAULT_ACCOUNT_PATH = Path("data/paper_account.json")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Paper auto-trader (simulated trades only)")
    parser.add_argument("--universe", default="tech_leaders", help="named stock group from config/universes.py")
    parser.add_argument("--watch", default="", help="comma-separated symbols to use instead of scanning a universe")
    parser.add_argument("--top-n", type=int, default=5, help="how many top-momentum symbols to consider")
    parser.add_argument("--strategy", default="ma_crossover", choices=list_strategies())
    parser.add_argument("--interval", default="1d", choices=SUPPORTED_AUTO_INTERVALS)
    parser.add_argument("--period", default=None, help="history window (default 1y for daily, 5d for intraday)")
    parser.add_argument("--account", type=Path, default=DEFAULT_ACCOUNT_PATH)
    parser.add_argument("--starting-cash", type=float, default=10_000.0)
    parser.add_argument("--ai", action="store_true", help="let Claude veto bearish buys (needs ANTHROPIC_API_KEY)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true", help="run one cycle and exit (default)")
    mode.add_argument("--loop", type=int, metavar="SECONDS", help="repeat every N seconds until Ctrl+C")
    return parser


def format_report(report: CycleReport) -> str:
    lines = [f"Cycle at {report.timestamp}", f"  Equity ${report.equity:,.2f}  Cash ${report.cash:,.2f}"]

    if report.halted_reason:
        lines.append(f"  !! {report.halted_reason}")

    for action in report.actions:
        price = "" if action.price is None else f" @ ${action.price:,.2f}"
        shares = f" x{action.shares}" if action.shares else ""
        lines.append(f"  {action.symbol:<6} {action.action:<5}{shares}{price}  {action.reason}")

    for symbol, error in report.errors.items():
        lines.append(f"  {symbol:<6} ERROR  {error}")

    return "\n".join(lines)


def main(argv=None, candle_fetcher=get_candles, scanner=None, analyst=None) -> int:
    args = build_parser().parse_args(argv)
    period = args.period or ("1y" if args.interval == "1d" else "5d")

    try:
        account = PaperAccount.load_or_create(args.account, args.starting_cash)
    except AccountFileError as exc:
        print(f"Cannot read {args.account}: {exc}", file=sys.stderr)
        return 1

    config = AutoTraderConfig(
        strategy=args.strategy,
        interval=args.interval,
        period=period,
        use_ai=args.ai,
    )
    trader = AutoTrader(
        account,
        limits=RiskLimits(),
        config=config,
        candle_fetcher=candle_fetcher,
        analyst=analyst,
        store_path=args.account,
    )

    def one_cycle() -> None:
        if args.watch.strip():
            candidates = [s for s in args.watch.split(",") if s.strip()]
        else:
            candidates = select_candidates(args.universe, args.top_n, scanner=scanner)

        print(format_report(trader.run_cycle(candidates)), flush=True)

    try:
        one_cycle()

        while args.loop:
            time.sleep(max(args.loop, 1))
            one_cycle()
    except KeyboardInterrupt:
        print("Stopped.")
    except ValueError as exc:  # e.g. unknown universe
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
