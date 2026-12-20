"""Run several paper accounts side by side on IDENTICAL data.

Every cycle the experiment fetches candles once, freezes them in a snapshot,
and gives every account the same prices, the same watch list and the same
clock. The only difference between accounts is what you chose to vary (for
example, unlimited trades vs. a daily cap), so differences in results are
caused by that choice and not by luck in timing or data.

Each account also gets compared with simply buying and holding SPY.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
import json
import os
from pathlib import Path
import re
import tempfile

from bot.auto_trader import AutoTrader, AutoTraderConfig, CycleReport
from bot.execution_costs import CostModel
from bot.fileutil import replace_file
from bot.performance import Scorecard, scorecard
from bot.risk_limits import RiskLimits
from bot.strategy_adapters import list_strategies, get_strategy
from bot.trading_account import PaperAccount, utc_now

BENCHMARK_SYMBOL = "SPY"
MAX_BENCHMARK_POINTS = 5000
NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")


class SnapshotCandleSource:
    """Fetches each symbol once per cycle and serves the same data to every account."""

    def __init__(self, inner: Callable):
        self.inner = inner
        self._data: dict[str, list] = {}
        self._errors: dict[str, str] = {}

    def refresh(self, symbols: Iterable[str], period: str, interval: str) -> None:
        unique = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))
        self._data, self._errors = {}, {}
        prefetch = getattr(self.inner, "prefetch", None)

        if callable(prefetch):
            try:
                prefetch(unique, period, interval)
            except Exception:
                pass

        for symbol in unique:
            try:
                candles = self.inner(symbol, period, interval)
            except Exception as exc:
                self._errors[symbol] = str(exc) or type(exc).__name__
                continue

            if candles:
                self._data[symbol] = candles
            else:
                self._errors[symbol] = "No candles returned"

    def prefetch(self, *args) -> None:
        """Accounts call this; the data is already fetched, so do nothing."""

    def last_price(self, symbol: str) -> float | None:
        candles = self._data.get(symbol.strip().upper())

        if not candles:
            return None

        return float(sorted(candles, key=lambda c: c.timestamp)[-1].close)

    def __call__(self, symbol: str, period: str, interval: str) -> list:
        key = symbol.strip().upper()

        if key in self._data:
            return self._data[key]

        raise ValueError(self._errors.get(key, f"{key} was not part of this cycle's data"))


@dataclass(frozen=True)
class ArmSpec:
    """One account in the experiment."""

    name: str  # used as the file name: lowercase letters, digits, - and _
    label: str
    limits: RiskLimits
    config: AutoTraderConfig

    def __post_init__(self) -> None:
        if not NAME_PATTERN.match(self.name):
            raise ValueError(
                "Arm names must be 1-32 characters: lowercase letters, digits, - or _"
            )


def cap_comparison_arms(
    limits: RiskLimits, config: AutoTraderConfig, cap: int
) -> list[ArmSpec]:
    """Two accounts that differ ONLY in the daily trade cap."""
    if isinstance(cap, bool) or not isinstance(cap, int) or cap < 1:
        raise ValueError("cap must be a whole number of at least 1")

    return [
        ArmSpec("unlimited", "Unlimited trades", replace(limits, max_trades_per_day=None), config),
        ArmSpec("capped", f"Capped at {cap} trades/day", replace(limits, max_trades_per_day=cap), config),
    ]


def strategy_comparison_arms(
    limits: RiskLimits,
    config: AutoTraderConfig,
    strategies: Sequence[str] | None = None,
) -> list[ArmSpec]:
    """One account per strategy, all with unlimited trades and the same limits."""
    arms = []

    for name in strategies or list_strategies():
        spec = get_strategy(name)
        arms.append(
            ArmSpec(
                name.replace("_", "-"),
                spec.label,
                replace(limits, max_trades_per_day=None),
                replace(config, strategy=name),
            )
        )

    return arms


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=path.name + ".",
        suffix=".tmp", delete=False,
    )

    try:
        with handle:
            json.dump(payload, handle)

        replace_file(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


class Experiment:
    def __init__(
        self,
        directory: str | Path,
        arms: Sequence[ArmSpec],
        starting_cash: float = 10_000.0,
        cost_model: CostModel | None = None,
        candle_source: Callable | None = None,
        slippage_fn: Callable[[str], float | None] | None = None,
        now_fn: Callable[[], datetime] = utc_now,
        benchmark_symbol: str = BENCHMARK_SYMBOL,
    ):
        if not arms:
            raise ValueError("An experiment needs at least one account")

        names = [arm.name for arm in arms]

        if len(set(names)) != len(names):
            raise ValueError("Account names must be unique")

        if len({(a.config.interval, a.config.period) for a in arms}) != 1:
            raise ValueError("All accounts must use the same candle size and history window")

        if candle_source is None:
            from bot.candle_source import BatchCandleSource

            candle_source = BatchCandleSource()

        self.directory = Path(directory)
        self.arms = list(arms)
        self.cost_model = cost_model
        self.slippage_fn = slippage_fn
        self.now_fn = now_fn
        self.benchmark_symbol = benchmark_symbol.strip().upper()
        self.snapshot = SnapshotCandleSource(candle_source)
        self.accounts: dict[str, PaperAccount] = {}

        for arm in self.arms:
            account = PaperAccount.load_or_create(
                self._account_path(arm), starting_cash, cost_model
            )

            if cost_model is not None:
                account.cost_model = cost_model

            self.accounts[arm.name] = account

        self.meta = self._load_meta()

    # ------------------------------------------------------------------

    def _account_path(self, arm: ArmSpec) -> Path:
        return self.directory / f"{arm.name}.json"

    @property
    def _meta_path(self) -> Path:
        return self.directory / "meta.json"

    def _load_meta(self) -> dict:
        try:
            data = json.loads(self._meta_path.read_text(encoding="utf-8"))

            if isinstance(data, dict) and isinstance(data.get("benchmark"), list):
                return data
        except (OSError, ValueError):
            pass

        return {"started_at": None, "benchmark_symbol": self.benchmark_symbol, "benchmark": []}

    # ------------------------------------------------------------------

    def run_cycle(self, candidates: Iterable[str]) -> dict[str, CycleReport]:
        now = self.now_fn()
        first = self.arms[0].config
        wanted = [s for s in dict.fromkeys(c.strip().upper() for c in candidates) if s]
        held = [s for acct in self.accounts.values() for s in acct.positions]
        symbols = list(dict.fromkeys(wanted + held + [self.benchmark_symbol]))

        self.snapshot.refresh(symbols, first.period, first.interval)

        reports: dict[str, CycleReport] = {}

        for arm in self.arms:
            account = self.accounts[arm.name]

            try:
                trader = AutoTrader(
                    account,
                    limits=arm.limits,
                    config=arm.config,
                    candle_fetcher=self.snapshot,
                    store_path=self._account_path(arm),
                    now_fn=lambda: now,
                    slippage_fn=self.slippage_fn,
                )
                reports[arm.name] = trader.run_cycle(wanted)
            except Exception as exc:  # one broken account must not stop the others
                reports[arm.name] = CycleReport(
                    timestamp=now.isoformat(),
                    errors={"cycle": f"{type(exc).__name__}: {exc}"},
                    equity=account.equity(),
                    cash=round(account.cash, 2),
                )

        price = self.snapshot.last_price(self.benchmark_symbol)

        if price is not None and price > 0:
            if self.meta["started_at"] is None:
                self.meta["started_at"] = now.isoformat()

            self.meta["benchmark"].append({"timestamp": now.isoformat(), "price": price})
            self.meta["benchmark"] = self.meta["benchmark"][-MAX_BENCHMARK_POINTS:]

        _write_json(self._meta_path, self.meta)
        return reports

    # ------------------------------------------------------------------

    def benchmark_return_pct(self) -> float | None:
        points = self.meta["benchmark"]

        if len(points) < 2:
            return None

        return (points[-1]["price"] / points[0]["price"] - 1) * 100

    def scorecards(self) -> list[Scorecard]:
        benchmark = self.benchmark_return_pct()
        labels = {arm.name: arm.label for arm in self.arms}

        return [
            scorecard(labels[name], account, benchmark_return_pct=benchmark)
            for name, account in self.accounts.items()
        ]

    def reset(self, starting_cash: float | None = None) -> None:
        for arm in self.arms:
            account = self.accounts[arm.name]
            account.reset(starting_cash)
            account.save(self._account_path(arm))

        self.meta = {"started_at": None, "benchmark_symbol": self.benchmark_symbol, "benchmark": []}
        _write_json(self._meta_path, self.meta)
