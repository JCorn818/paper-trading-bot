"""Automated paper trading: scan, signal, risk-check, trade.

One call to AutoTrader.run_cycle() does this for each stock:
  1. Fetch candles and drop the one still forming.
  2. Apply stop-loss / take-profit exits to open positions.
  3. Run the chosen strategy on the finished candles (once per new candle).
  4. For a BUY: size it with the risk limits, optionally ask the AI to
     review it, then buy in the paper account. For a SELL: sell the position.
Everything is simulated. Signals use finished candles; fills use the latest
price plus slippage.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from bot.ai_analysis import ClaudeAnalyst, build_snapshot, review_buy
from bot.candle_source import drop_incomplete, get_candles
from bot.market_hours import in_flatten_window
from bot.risk_limits import RiskEngine, RiskLimits
from bot.strategy_adapters import get_strategy
from bot.trading_account import (
    AccountTrade,
    PaperAccount,
    market_day,
    utc_now,
)


@dataclass(frozen=True)
class AutoTraderConfig:
    strategy: str = "ma_crossover"
    interval: str = "1d"
    period: str = "1y"
    use_ai: bool = False
    ai_min_confidence: float = 0.6
    ai_fail_open: bool = False
    # Day-trading options. None / 0 means off.
    flatten_minutes_before_close: int | None = None  # sell everything, stop buying
    reentry_cooldown_minutes: float = 0.0  # wait after selling a symbol before re-buying it


@dataclass(frozen=True)
class SymbolAction:
    symbol: str
    action: str  # BUY, SELL, HOLD, or SKIP
    signal: str
    reason: str
    shares: int = 0
    price: float | None = None
    ai_note: str = ""


@dataclass
class CycleReport:
    timestamp: str
    actions: list[SymbolAction] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)
    equity: float = 0.0
    cash: float = 0.0
    halted_reason: str | None = None
    closing_window: bool = False

    @property
    def trades_made(self) -> int:
        return sum(1 for a in self.actions if a.action in {"BUY", "SELL"})


def _unique_upper(symbols: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []

    for symbol in symbols:
        if not isinstance(symbol, str) or not symbol.strip():
            continue

        key = symbol.strip().upper()

        if key not in seen:
            seen.add(key)
            cleaned.append(key)

    return cleaned


def select_candidates(
    universe_name: str,
    top_n: int = 5,
    min_score: float | None = 0.0,
    scanner: Callable | None = None,
) -> list[str]:
    """Pick the strongest-momentum symbols from a universe.

    min_score=0.0 keeps only stocks with positive recent momentum; pass
    None to keep everything. top_n=0 means no limit.
    """
    if scanner is None:
        from bot.market_scanner import scan_universe

        scanner = scan_universe

    report = scanner(universe_name)
    picks = [
        result.symbol
        for result in report.results
        if min_score is None or result.score > min_score
    ]

    return picks[:top_n] if top_n and top_n > 0 else picks


class AutoTrader:
    def __init__(
        self,
        account: PaperAccount,
        limits: RiskLimits | None = None,
        config: AutoTraderConfig | None = None,
        candle_fetcher: Callable = get_candles,
        analyst: ClaudeAnalyst | None = None,
        store_path: str | Path | None = None,
        now_fn: Callable[[], datetime] = utc_now,
        slippage_fn: Callable[[str], float | None] | None = None,
    ):
        self.account = account
        self.risk = RiskEngine(limits)
        self.config = config or AutoTraderConfig()
        self.strategy = get_strategy(self.config.strategy)
        self.candle_fetcher = candle_fetcher
        self.analyst = analyst
        self.store_path = Path(store_path) if store_path else None
        self.now_fn = now_fn
        self.slippage_fn = slippage_fn

        if self.config.use_ai and self.analyst is None:
            self.analyst = ClaudeAnalyst()

    # ------------------------------------------------------------------

    def run_cycle(self, candidates: Iterable[str]) -> CycleReport:
        account = self.account
        now = self.now_fn()
        today = market_day(now)
        wanted = _unique_upper(candidates)
        tracked = wanted + [s for s in account.positions if s not in wanted]

        report = CycleReport(timestamp=now.isoformat())
        raw: dict[str, list] = {}
        complete: dict[str, list] = {}

        prefetch = getattr(self.candle_fetcher, "prefetch", None)

        if callable(prefetch):
            try:
                prefetch(tracked, self.config.period, self.config.interval)
            except Exception:
                pass  # per-symbol fetching below is the fallback

        for symbol in tracked:
            try:
                candles = self.candle_fetcher(
                    symbol, self.config.period, self.config.interval
                )
            except Exception as exc:
                report.errors[symbol] = str(exc) or type(exc).__name__
                continue

            if not candles:
                report.errors[symbol] = "No candles returned"
                continue

            ordered = sorted(candles, key=lambda candle: candle.timestamp)
            raw[symbol] = ordered
            complete[symbol] = drop_incomplete(
                ordered, self.config.interval, now
            )

        prices = {symbol: float(c[-1].close) for symbol, c in raw.items()}

        account.begin_day(account.equity(prices), today)

        if self.risk.daily_loss_hit(account, account.equity(prices)):
            report.halted_reason = (
                "Daily loss limit reached: no new buys until the next market day"
            )

        exited: set[str] = set()

        for exit_signal in self.risk.exit_signals(account, prices):
            report.actions.append(
                self._sell(
                    exit_signal.symbol,
                    prices[exit_signal.symbol],
                    now,
                    signal=exit_signal.kind,
                    reason=exit_signal.reason,
                )
            )
            exited.add(exit_signal.symbol)

        minutes = self.config.flatten_minutes_before_close
        report.closing_window = bool(minutes) and in_flatten_window(now, minutes)

        if report.closing_window:
            for symbol in list(account.positions):
                if symbol in exited or symbol not in prices:
                    continue

                report.actions.append(
                    self._sell(
                        symbol,
                        prices[symbol],
                        now,
                        signal="FLATTEN",
                        reason=f"Closing all positions before the close ({minutes} min)",
                    )
                )
                exited.add(symbol)

        for symbol in tracked:
            if symbol in exited or symbol in report.errors:
                continue

            report.actions.append(
                self._process_symbol(
                    symbol,
                    complete.get(symbol, []),
                    prices[symbol],
                    now,
                    today,
                    prices,
                    entry_block=(
                        "Closing window: no new positions"
                        if report.closing_window
                        else None if symbol in wanted
                        else "Not on the current watch list"
                    ),
                )
            )

        report.equity = account.mark(prices, now)
        report.cash = round(account.cash, 2)

        if self.store_path is not None:
            account.save(self.store_path)

        return report

    # ------------------------------------------------------------------

    def _process_symbol(
        self,
        symbol: str,
        candles: list,
        price: float,
        now: datetime,
        today,
        prices: dict[str, float],
        entry_block: str | None,
    ) -> SymbolAction:
        account = self.account
        spec = self.strategy

        if len(candles) < spec.min_candles:
            return SymbolAction(
                symbol, "SKIP", "HOLD",
                f"Needs {spec.min_candles} finished candles, have {len(candles)}",
                price=price,
            )

        latest = candles[-1].timestamp.isoformat()

        if account.last_candle.get(symbol) == latest:
            return SymbolAction(
                symbol, "SKIP", "HOLD",
                "No new finished candle since the last cycle",
                price=price,
            )

        decision = spec.func(candles)
        held = symbol in account.positions
        mark_processed = True

        if decision.signal == "SELL":
            if held:
                action = self._sell(
                    symbol, price, now, signal="SELL", reason=decision.reason
                )
            else:
                action = SymbolAction(
                    symbol, "HOLD", "SELL", "Sell signal but no position",
                    price=price,
                )

        elif decision.signal == "BUY":
            if held:
                action = SymbolAction(
                    symbol, "HOLD", "BUY", "Buy signal but already holding",
                    price=price,
                )
            elif entry_block is not None:
                action = SymbolAction(
                    symbol, "HOLD", "BUY", entry_block, price=price,
                )
            else:
                action, mark_processed = self._buy(
                    symbol, candles, price, now, today, prices, decision
                )

        else:
            action = SymbolAction(
                symbol, "HOLD", "HOLD", decision.reason, price=price
            )

        if mark_processed:
            account.last_candle[symbol] = latest

        return action

    def _buy(
        self,
        symbol: str,
        candles: list,
        price: float,
        now: datetime,
        today,
        prices: dict[str, float],
        decision,
    ) -> tuple[SymbolAction, bool]:
        account = self.account
        slippage = self._slippage(symbol)

        if self._cooling_down(symbol, now):
            return (
                SymbolAction(
                    symbol, "SKIP", "BUY",
                    "Cooling down after a recent sale of this stock",
                    price=price,
                ),
                True,
            )

        sizing = self.risk.size_buy(
            account, symbol, price, account.equity(prices), today,
            slippage_bps=slippage,
        )

        if not sizing.approved:
            return (
                SymbolAction(symbol, "SKIP", "BUY", sizing.reason, price=price),
                True,
            )

        ai_note = ""

        if self.config.use_ai and self.analyst is not None:
            verdict = self.analyst.analyze(
                build_snapshot(symbol, candles), "BUY", decision.reason
            )
            allowed, ai_note = review_buy(
                verdict,
                self.config.ai_min_confidence,
                self.config.ai_fail_open,
            )

            if not allowed:
                # If the AI itself was unavailable, try this candle again later.
                return (
                    SymbolAction(
                        symbol, "SKIP", "BUY", ai_note,
                        price=price, ai_note=ai_note,
                    ),
                    verdict.error is None,
                )

        try:
            trade = account.buy(
                symbol, sizing.shares, price, timestamp=now,
                reason=decision.reason, slippage_bps=slippage,
            )
        except ValueError as exc:
            return (
                SymbolAction(symbol, "SKIP", "BUY", str(exc), price=price),
                True,
            )

        return self._trade_action(trade, "BUY", decision.reason, ai_note), True

    def _sell(
        self,
        symbol: str,
        price: float,
        now: datetime,
        signal: str,
        reason: str,
    ) -> SymbolAction:
        check = self.risk.check_sell(self.account, symbol)

        if not check.approved:
            return SymbolAction(symbol, "SKIP", signal, check.reason, price=price)

        try:
            trade = self.account.sell(
                symbol, check.shares, price, timestamp=now,
                reason=f"{signal}: {reason}", slippage_bps=self._slippage(symbol),
            )
        except ValueError as exc:
            return SymbolAction(symbol, "SKIP", signal, str(exc), price=price)

        return self._trade_action(trade, signal, reason)

    def _slippage(self, symbol: str) -> float | None:
        if self.slippage_fn is None:
            return None

        try:
            return self.slippage_fn(symbol)
        except Exception:
            return None

    def _cooling_down(self, symbol: str, now: datetime) -> bool:
        minutes = self.config.reentry_cooldown_minutes

        if minutes <= 0:
            return False

        for trade in reversed(self.account.trades):
            if trade.symbol == symbol and trade.side == "SELL":
                try:
                    sold_at = datetime.fromisoformat(trade.timestamp)
                except ValueError:
                    return False

                if sold_at.tzinfo is None:
                    sold_at = sold_at.replace(tzinfo=now.tzinfo)

                return now - sold_at < timedelta(minutes=minutes)

        return False

    @staticmethod
    def _trade_action(
        trade: AccountTrade, signal: str, reason: str, ai_note: str = ""
    ) -> SymbolAction:
        return SymbolAction(
            symbol=trade.symbol,
            action=trade.side,
            signal=signal,
            reason=reason,
            shares=trade.shares,
            price=trade.fill_price,
            ai_note=ai_note,
        )
