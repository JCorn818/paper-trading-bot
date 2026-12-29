"""Compare accounts side by side on identical data.

Two ready-made experiments:
  - Unlimited trades vs. a daily trade cap (everything else identical).
  - One account per strategy (all unlimited).
Every account sees the same prices, the same watch list and the same clock,
and each is compared with simply buying and holding SPY. Paper money only.
"""

from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

from bot.account_display import (
    actions_frame,
    comparison_curve,
    positions_frame,
    scorecard_frame,
    trades_frame,
)
from bot.auto_trader import AutoTraderConfig, select_candidates
from bot.candle_source import (
    SUPPORTED_AUTO_INTERVALS,
    BatchCandleSource,
    get_candles_batch,
)
from bot.execution_costs import CostModel
from bot.experiment import (
    Experiment,
    cap_comparison_arms,
    strategy_comparison_arms,
)
from bot.instance_lock import lock_holder
from bot.market_screener import ScreenerCache, ScreenerConfig
from bot.risk_limits import RiskLimits
from bot.scan_progress import ProgressBarReporter
from bot.strategy_adapters import STRATEGIES
from bot.symbol_directory import load_symbols
from bot.trading_account import AccountFileError, utc_now
from config.universes import list_universes

DATA_DIR = ROOT / "data"
EXPERIMENTS_DIR = DATA_DIR / "experiments"
SYMBOL_CACHE_PATH = DATA_DIR / "symbols.json"

MODE_CAP = "Unlimited trades vs. capped trades"
MODE_STRATEGIES = "Compare strategies (all unlimited)"
PRESET = "Preset stock group"
WHOLE_MARKET = "Whole US market (screener)"

st.set_page_config(page_title="Compare Accounts", page_icon="⚖️", layout="wide")

st.title("⚖️ Compare Accounts")
st.caption(
    "Several paper accounts trade side by side on identical data, so any "
    "difference in results comes from the one thing you changed · "
    "Simulated money only"
)

mode = st.radio(
    "What do you want to compare?",
    [MODE_CAP, MODE_STRATEGIES],
    horizontal=True,
    key="cmp_mode",
)
mode_key = "cap" if mode == MODE_CAP else "strategies"
folder = EXPERIMENTS_DIR / mode_key
runner = lock_holder(folder / "runner.lock")
read_only = runner is not None

if read_only:
    st.info(
        f"The day-trading runner (process {runner['pid']}) is running this "
        "experiment, so this page is read-only and refreshes every 15 seconds."
    )


# =========================================================
# SETTINGS
# =========================================================

with st.expander("⚙️ Settings", expanded=not folder.exists()):
    c1, c2, c3 = st.columns(3)

    if mode == MODE_CAP:
        cap = c1.number_input(
            "Daily trade cap for the second account",
            min_value=1, max_value=10_000, value=10, step=1, key="cmp_cap",
            help="Account 1 has no limit. Account 2 stops opening trades after this many in a market day.",
        )
        strategy_key = c1.selectbox(
            "Strategy (both accounts)",
            list(STRATEGIES),
            format_func=lambda key: STRATEGIES[key].label,
            key="cmp_strategy",
        )
    else:
        cap = None
        strategy_key = "ma_crossover"
        c1.caption("Every strategy gets its own account with unlimited trades.")

    scan_source = c2.radio(
        "What to scan", [PRESET, WHOLE_MARKET], key="cmp_scan",
        help="Whole market = every US-listed stock, ranked for heavy volume and rising prices.",
    )
    universe_name = c2.selectbox(
        "Stock group", list_universes(),
        format_func=lambda name: name.replace("_", " ").title(),
        key="cmp_universe", disabled=scan_source != PRESET,
    )
    top_n = c2.number_input(
        "Top stocks to consider", min_value=1, max_value=50,
        value=5 if scan_source == PRESET else 15, step=1,
        key=f"cmp_top_n_{scan_source}",
    )
    min_price = c2.number_input(
        "Whole market: minimum price ($)", min_value=0.5, max_value=1000.0,
        value=1.0, step=0.5, key="cmp_min_price", disabled=scan_source != WHOLE_MARKET,
    )
    min_volume = c2.number_input(
        "Whole market: minimum average daily shares", min_value=10_000,
        max_value=50_000_000, value=300_000, step=50_000, key="cmp_min_volume",
        disabled=scan_source != WHOLE_MARKET,
    )

    interval = c3.selectbox(
        "Candle size", SUPPORTED_AUTO_INTERVALS, index=SUPPORTED_AUTO_INTERVALS.index("5m"),
        key="cmp_interval",
    )
    period = c3.selectbox(
        "History window",
        ["6mo", "1y", "2y"] if interval == "1d" else ["5d", "1mo"],
        key=f"cmp_period_{interval}",
    )
    slippage_bps = c3.number_input(
        "Default slippage (basis points)", min_value=0.0, max_value=500.0,
        value=5.0, step=1.0, key="cmp_slip",
        help="The whole-market screener charges more for thin, cheap stocks.",
    )
    starting_cash = c3.number_input(
        "Starting cash per account ($)", min_value=100.0, max_value=1_000_000.0,
        value=10_000.0, step=500.0, key="cmp_cash",
        disabled=folder.exists(),
        help="Fixed once the experiment starts. Use Reset below to change it.",
    )

with st.expander("🛡️ Risk limits (identical for every account)"):
    r1, r2, r3, r4 = st.columns(4)
    max_trade_value = r1.number_input("Max $ per buy", 10.0, 100_000.0, 1_000.0, 100.0, key="cmp_trade_value")
    max_position_pct = r1.number_input("Max % of equity per stock", 1.0, 100.0, 10.0, 1.0, key="cmp_pos_pct")
    max_open = r2.number_input("Max open positions", 1, 50, 8, 1, key="cmp_max_open")
    daily_loss_pct = r2.number_input("Stop buying after a daily loss of (%)", 0.5, 100.0, 5.0, 0.5, key="cmp_daily_loss")
    stop_loss_pct = r3.number_input("Stop-loss (% below cost)", 0.5, 99.0, 3.0, 0.5, key="cmp_stop")
    take_profit_pct = r3.number_input("Take-profit (% above cost, 0 = off)", 0.0, 500.0, 6.0, 1.0, key="cmp_take")
    flatten_minutes = r4.number_input("Close everything this many minutes before the close (0 = off)", 0, 120, 10, 5, key="cmp_flatten")
    cooldown_minutes = r4.number_input("Wait before re-buying a stock just sold (minutes)", 0.0, 240.0, 5.0, 5.0, key="cmp_cooldown")

try:
    base_limits = RiskLimits(
        max_trade_value=float(max_trade_value),
        max_position_pct=float(max_position_pct) / 100,
        max_open_positions=int(max_open),
        min_cash_reserve_pct=0.10,
        max_daily_loss_pct=float(daily_loss_pct) / 100,
        max_trades_per_day=None,
        stop_loss_pct=float(stop_loss_pct) / 100,
        take_profit_pct=(float(take_profit_pct) / 100) if take_profit_pct > 0 else None,
    )
    config = AutoTraderConfig(
        strategy=strategy_key,
        interval=interval,
        period=period,
        flatten_minutes_before_close=int(flatten_minutes) or None,
        reentry_cooldown_minutes=float(cooldown_minutes),
    )
    cost_model = CostModel(slippage_bps=float(slippage_bps))
    arms = (
        cap_comparison_arms(base_limits, config, int(cap))
        if mode == MODE_CAP
        else strategy_comparison_arms(base_limits, config)
    )
except ValueError as exc:
    st.error(f"Check your settings: {exc}")
    st.stop()


# =========================================================
# BUILDING BLOCKS
# =========================================================

@st.cache_resource
def get_batch_source() -> BatchCandleSource:
    return BatchCandleSource()


@st.cache_resource
def get_screener(price: float, volume: float) -> ScreenerCache:
    screener_config = ScreenerConfig(min_price=price, min_avg_volume=volume)

    def symbols() -> list[str]:
        return [item.symbol for item in load_symbols(SYMBOL_CACHE_PATH)]

    return ScreenerCache(screener_config, symbols, get_candles_batch)


def build_experiment(slippage_fn=None) -> Experiment:
    return Experiment(
        folder,
        arms,
        starting_cash=float(starting_cash),
        cost_model=cost_model,
        candle_source=get_batch_source(),
        slippage_fn=slippage_fn,
        now_fn=utc_now,
    )


def pick_candidates():
    """Return (symbols to watch, slippage lookup)."""
    if scan_source == WHOLE_MARKET:
        screener = get_screener(float(min_price), float(min_volume))
        reporter = ProgressBarReporter(st.progress)  # appears only if a scan actually runs

        try:
            picks = screener.candidates(int(top_n), progress=reporter)
        finally:
            reporter.clear()

        return picks, screener.slippage_for

    return select_candidates(universe_name, int(top_n)), None


try:
    build_experiment()
except AccountFileError as exc:
    st.error(f"A saved account in this experiment could not be read: {exc}")

    if st.button("Back up the unreadable files and start fresh"):
        shutil.move(str(folder), str(folder.with_name(f"{folder.name}.corrupt-{utc_now():%Y%m%d%H%M%S}")))
        st.rerun()

    st.stop()


def run_cycle() -> None:
    message = (
        "Scanning the whole market (the first scan takes a few minutes)..."
        if scan_source == WHOLE_MARKET
        else "Running one cycle for every account..."
    )

    try:
        with st.spinner(message):
            candidates, slippage_fn = pick_candidates()
            experiment = build_experiment(slippage_fn)
            reports = experiment.run_cycle(candidates)
    except Exception as exc:
        st.error(f"The cycle failed and nothing was changed: {exc}")
        return

    st.session_state[f"cmp_report_{mode_key}"] = {
        "reports": reports,
        "candidates": candidates,
    }


# =========================================================
# RUN CONTROLS
# =========================================================

if read_only:
    run_clicked = False
    auto_on = False
    refresh_seconds = 15
else:
    b1, b2, b3 = st.columns([1, 1, 2])
    run_clicked = b1.button("▶ Run one cycle now", type="primary", use_container_width=True, key="cmp_run")
    auto_on = b2.checkbox("Run automatically while this page is open", value=False, key="cmp_auto")
    refresh_seconds = b3.selectbox(
        "Run every", [30, 60, 300, 900],
        index=1,
        format_func=lambda s: f"{s} seconds" if s < 60 else f"{s // 60} minute(s)",
        key="cmp_every",
    )
    command = "--compare-cap " + str(int(cap)) if mode == MODE_CAP else "--compare-strategies"
    st.warning(
        "Automatic mode only runs while this page stays open. For constant "
        f"all-day running, use `python -m bot.day_trader {command}` in a terminal "
        "(this page will then show its progress)."
    )

if run_clicked:
    run_cycle()


# =========================================================
# RESULTS
# =========================================================

@st.fragment(run_every=refresh_seconds if (auto_on or read_only) else None)
def results_view():
    if auto_on and not read_only:
        run_cycle()

    experiment = build_experiment()
    cards = experiment.scorecards()
    benchmark = experiment.benchmark_return_pct()

    m1, m2, m3 = st.columns(3)
    m1.metric("Buy-and-hold SPY", "-" if benchmark is None else f"{benchmark:+.2f}%")
    m2.metric("Cycles recorded", len(experiment.meta["benchmark"]))
    m3.metric("Most closed trades", max(card.closed_trades for card in cards))

    if all(card.closed_trades < 30 for card in cards):
        st.warning(
            "Too early to judge. Results from fewer than 30 closed trades per "
            "account are mostly luck. Let it run for weeks before drawing conclusions."
        )

    st.subheader("Scorecard")
    st.dataframe(scorecard_frame(cards), use_container_width=True)

    st.subheader("Equity over time")
    curve = comparison_curve(experiment)

    if len(curve) >= 2:
        st.line_chart(curve, y_label="Equity ($)")
    else:
        st.caption("The chart appears after two or more cycles.")

    stored = st.session_state.get(f"cmp_report_{mode_key}")
    tabs = st.tabs([arm.label for arm in arms])

    for tab, arm in zip(tabs, arms):
        account = experiment.accounts[arm.name]

        with tab:
            if stored is not None and arm.name in stored["reports"]:
                report = stored["reports"][arm.name]

                if report.halted_reason:
                    st.error(report.halted_reason)

                st.caption(f"Last cycle: {report.timestamp} · trades made: {report.trades_made}")
                actions = actions_frame(report)

                if not actions.empty:
                    st.dataframe(actions, use_container_width=True, hide_index=True)

            st.markdown("**Open positions**")
            positions = positions_frame(account)

            if positions.empty:
                st.caption("None")
            else:
                st.dataframe(positions, use_container_width=True, hide_index=True)

            st.markdown("**Trade history**")
            trades = trades_frame(account)

            if trades.empty:
                st.caption("No trades yet")
            else:
                st.dataframe(trades, use_container_width=True, hide_index=True)

    with st.expander("How to read this"):
        st.markdown(
            "- **Beat SPY by** compares each account with just buying SPY at the start. "
            "If an account can't beat that, the trading isn't adding anything.\n"
            "- **Profit factor** is total won divided by total lost; above 1 means winners outweigh losers.\n"
            "- **Costs paid** is slippage plus commissions. More trades means more costs.\n"
            "- **How much to trust this** counts closed trades. Few trades means luck can look like skill.\n"
            "- Paper fills are optimistic, especially for small, thin stocks."
        )


results_view()


# =========================================================
# RESET
# =========================================================

with st.expander("⚠️ Reset this experiment"):
    reset_cash = st.number_input(
        "New starting cash per account ($)", min_value=100.0, max_value=1_000_000.0,
        value=10_000.0, step=500.0, key="cmp_reset_cash",
    )
    confirm = st.checkbox("I understand this erases every account in this experiment", key="cmp_confirm")

    if st.button("Erase and start over", disabled=(not confirm) or read_only, key="cmp_reset"):
        build_experiment().reset(float(reset_cash))
        st.session_state.pop(f"cmp_report_{mode_key}", None)
        st.rerun()
