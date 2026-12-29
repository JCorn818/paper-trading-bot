"""Scan the whole US market for stocks that are "in play" today.

Stage 1 (this module): download daily candles for thousands of symbols in
batches, compute a few measures, drop illiquid or tiny-priced names, and rank
what is left. The AutoTrader then runs its strategy on only the top few.

The ranking favours stocks that are rising today AND trading much more volume
than usual, which is where day-trading opportunities tend to be. It is a
screen, not a prediction.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
import math
import threading

from bot.candle_source import get_candles_batch
from bot.market_hours import session_fraction
from bot.scan_progress import ProgressCallback, ScanProgress, notify
from bot.trading_account import utc_now


@dataclass(frozen=True)
class ScreenerConfig:
    min_price: float = 1.0
    max_price: float | None = None
    min_avg_volume: float = 300_000
    min_avg_dollar_volume: float = 2_000_000
    min_rvol: float = 1.0  # today's volume pace vs the 20-day average
    include_etfs: bool = False
    batch_size: int = 200
    refresh_seconds: float = 600.0

    def __post_init__(self) -> None:
        for name in ("min_price", "min_avg_volume", "min_avg_dollar_volume", "min_rvol", "refresh_seconds"):
            value = getattr(self, name)

            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be a non-negative number")

        if self.max_price is not None and self.max_price <= self.min_price:
            raise ValueError("max_price must be above min_price")

        if self.batch_size < 1:
            raise ValueError("batch_size must be at least 1")


@dataclass(frozen=True)
class ScreenResult:
    symbol: str
    price: float
    avg_volume: float
    avg_dollar_volume: float
    rvol: float
    day_change_pct: float
    momentum_5d_pct: float
    score: float
    slippage_bps: float


@dataclass
class ScreenReport:
    results: list[ScreenResult] = field(default_factory=list)
    slippage_by_symbol: dict[str, float] = field(default_factory=dict)
    symbols_requested: int = 0
    symbols_with_data: int = 0
    failed_batches: int = 0
    timestamp: str = ""


@dataclass
class ScanState:
    """A scan that may be paused and continued.

    The cache keeps one while a scan is running. If the scan is cancelled
    part-way (for example a dashboard click cancels the run), the batches
    already fetched are kept, so the next run continues instead of asking
    Yahoo for them all again.
    """

    symbols: list[str]
    batch_size: int
    started: datetime
    report: ScreenReport
    next_batch: int = 0

    @classmethod
    def new(cls, symbols: list[str], batch_size: int, started: datetime) -> "ScanState":
        report = ScreenReport(symbols_requested=len(symbols), timestamp=started.isoformat())
        return cls(symbols=symbols, batch_size=batch_size, started=started, report=report)

    @property
    def batches_total(self) -> int:
        return math.ceil(len(self.symbols) / self.batch_size)

    def matches(self, symbols: list[str], batch_size: int) -> bool:
        return self.symbols == symbols and self.batch_size == batch_size


def _clean(symbols: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))


def estimate_slippage_bps(price: float, avg_dollar_volume: float) -> float:
    """Rough one-way slippage: thinner or cheaper stocks cost more to trade."""
    if avg_dollar_volume >= 50_000_000:
        tier = 5.0
    elif avg_dollar_volume >= 10_000_000:
        tier = 10.0
    elif avg_dollar_volume >= 2_000_000:
        tier = 25.0
    else:
        tier = 50.0

    # A 1-cent half-spread is a big slice of a low-priced stock.
    tick_cost = 50.0 / price if price > 0 else tier

    return round(min(max(tier, tick_cost), 300.0), 2)


def compute_metrics(
    symbol: str,
    candles: Sequence,
    now: datetime,
) -> ScreenResult | None:
    """Turn a stock's daily candles into screening measures (None if unusable)."""
    ordered = sorted(candles, key=lambda candle: candle.timestamp)

    if len(ordered) < 7:
        return None

    latest = ordered[-1]
    prior = ordered[:-1][-20:]
    volumes = [c.volume for c in prior if c.volume is not None]

    if len(volumes) < 5 or latest.volume is None:
        return None

    avg_volume = sum(volumes) / len(volumes)
    avg_dollar = sum(c.close * c.volume for c in prior if c.volume is not None) / len(volumes)
    price = float(latest.close)
    prev_close = float(prior[-1].close)

    if avg_volume <= 0 or prev_close <= 0 or price <= 0:
        return None

    day_change = (price / prev_close - 1) * 100
    reference = ordered[-6].close if len(ordered) >= 6 else prior[0].close
    momentum = (price / float(reference) - 1) * 100
    rvol = latest.volume / (avg_volume * max(session_fraction(now), 0.05))
    score = (day_change + 0.5 * momentum) * min(rvol, 5.0)

    return ScreenResult(
        symbol=symbol,
        price=round(price, 4),
        avg_volume=round(avg_volume),
        avg_dollar_volume=round(avg_dollar),
        rvol=round(rvol, 2),
        day_change_pct=round(day_change, 2),
        momentum_5d_pct=round(momentum, 2),
        score=round(score, 2),
        slippage_bps=estimate_slippage_bps(price, avg_dollar),
    )


def passes_filters(result: ScreenResult, config: ScreenerConfig) -> bool:
    if result.price < config.min_price:
        return False

    if config.max_price is not None and result.price > config.max_price:
        return False

    return (
        result.avg_volume >= config.min_avg_volume
        and result.avg_dollar_volume >= config.min_avg_dollar_volume
        and result.rvol >= config.min_rvol
        and result.score > 0  # long-only: skip stocks that are falling
    )


def screen_symbols(
    symbols: Sequence[str],
    config: ScreenerConfig | None = None,
    batch_fetcher: Callable = get_candles_batch,
    now: datetime | None = None,
    progress: ProgressCallback | None = None,
    state: ScanState | None = None,
) -> ScreenReport:
    """Screen many symbols; returns the survivors ranked best-first.

    progress: optional callback that receives a ScanProgress before the first
    batch and after every batch (failed ones included). Batches still run one
    at a time, in order.
    state: optional ScanState to continue and update (used by ScreenerCache).
    """
    config = config or ScreenerConfig()

    if state is None:
        moment = now or utc_now()
        state = ScanState.new(_clean(symbols), config.batch_size, moment)

    report = state.report
    cleaned = state.symbols
    moment = state.started
    total_batches = state.batches_total
    resumed = state.next_batch > 0

    def snapshot() -> ScanProgress:
        return ScanProgress(
            batches_done=state.next_batch,
            batches_total=total_batches,
            symbols_done=min(state.next_batch * state.batch_size, len(cleaned)),
            symbols_total=len(cleaned),
            symbols_with_data=report.symbols_with_data,
            failed_batches=report.failed_batches,
            resumed=resumed,
        )

    notify(progress, snapshot())

    for index in range(state.next_batch, total_batches):
        start = index * state.batch_size
        chunk = cleaned[start:start + state.batch_size]

        try:
            data = batch_fetcher(chunk, "2mo", "1d")
        except Exception:
            report.failed_batches += 1
        else:
            # Work on this batch off to the side, then add it all at once, so a
            # batch is never half-counted if something goes wrong part-way.
            slippage: dict[str, float] = {}
            passed: list[ScreenResult] = []

            for symbol, candles in data.items():
                metrics = compute_metrics(symbol, candles, moment)

                if metrics is None:
                    continue

                slippage[symbol] = metrics.slippage_bps

                if passes_filters(metrics, config):
                    passed.append(metrics)

            report.symbols_with_data += len(data)
            report.slippage_by_symbol.update(slippage)
            report.results.extend(passed)

        state.next_batch = index + 1
        notify(progress, snapshot())

    report.results.sort(key=lambda result: result.score, reverse=True)
    return report


class ScreenerCache:
    """Keeps the latest screen and refreshes it when it gets stale."""

    def __init__(
        self,
        config: ScreenerConfig,
        symbols_provider: Callable[[], Sequence[str]],
        batch_fetcher: Callable = get_candles_batch,
        clock: Callable[[], datetime] = utc_now,
    ):
        self.config = config
        self.symbols_provider = symbols_provider
        self.batch_fetcher = batch_fetcher
        self.clock = clock
        self.report: ScreenReport | None = None
        self.last_error: str | None = None
        self._refreshed_at: datetime | None = None
        self._partial: ScanState | None = None  # a cancelled scan we can continue
        # Only one scan at a time, even if several dashboard sessions share this
        # cache: a second caller waits, then reuses the first one's result.
        self._lock = threading.Lock()

    def get(
        self,
        force: bool = False,
        progress: ProgressCallback | None = None,
    ) -> ScreenReport:
        with self._lock:
            now = self.clock()
            stale = (
                self._refreshed_at is None
                or (now - self._refreshed_at).total_seconds() >= self.config.refresh_seconds
            )

            if force or stale:
                try:
                    fresh = self._scan(now, progress)

                    if fresh.symbols_with_data == 0 and self.report is not None:
                        raise RuntimeError("Screen returned no data; keeping the previous one")

                    self.report = fresh
                    self.last_error = None
                except Exception as exc:
                    # A real failure starts over next time. (A cancellation is not
                    # an Exception, so it skips this and keeps the partial scan.)
                    self._partial = None
                    self.last_error = str(exc) or type(exc).__name__

                    if self.report is None:
                        raise

                self._refreshed_at = now

            return self.report

    def _scan(self, now: datetime, progress: ProgressCallback | None) -> ScreenReport:
        cleaned = _clean(self.symbols_provider())
        state = self._partial
        reusable = (
            state is not None
            and state.matches(cleaned, self.config.batch_size)
            and (now - state.started).total_seconds() < self.config.refresh_seconds
        )

        if not reusable:
            state = ScanState.new(cleaned, self.config.batch_size, now)

        self._partial = state
        report = screen_symbols(
            cleaned, self.config, self.batch_fetcher, progress=progress, state=state
        )
        self._partial = None
        return report

    def candidates(self, top_n: int, progress: ProgressCallback | None = None) -> list[str]:
        results = self.get(progress=progress).results
        return [r.symbol for r in (results[:top_n] if top_n > 0 else results)]

    def slippage_for(self, symbol: str) -> float | None:
        if self.report is None:
            return None

        return self.report.slippage_by_symbol.get(symbol.strip().upper())
