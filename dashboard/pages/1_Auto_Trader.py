"""Auto Trader page: a persistent paper portfolio that trades by rules.

Streamlit lists this page in the sidebar automatically because it lives in
dashboard/pages/. Everything here is simulated: no real orders are placed.
"""

from pathlib import Path
import os
import sys

ROOT = Path(__file__).resolve().parents[2]

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

from bot.account_display import (
    actions_frame,
    equity_frame,
    positions_frame,
    trades_frame,
)
from bot.auto_trader import AutoTrader, AutoTraderConfig, select_candidates
from bot.candle_source import (
    SUPPORTED_AUTO_INTERVALS,
    BatchCandleSource,
    get_candles_batch,
)
from bot.execution_costs import CostModel
from bot.instance_lock import lock_holder
from bot.market_screener import ScreenerCache, ScreenerConfig
from bot.risk_limits import RiskLimits
from bot.scan_progress import ProgressBarReporter
from bot.strategy_adapters import STRATEGIES
from bot.symbol_directory import load_symbols
from bot.trading_account import (
    AccountFileError,
    PaperAccount,
    back_up_corrupt_file,
)
from config.universes import get_universe, list_universes

ACCOUNT_PATH = ROOT / "data" / "paper_account.json"
LOCK_PATH = ROOT / "data" / "auto_trader.lock"
SYMBOL_CACHE_PATH = ROOT / "data" / "symbols.json"
PRESET = "Preset stock group"
WHOLE_MARKET = "Whole US market (screener)"

st.set_page_config(page_title="Auto Trader", page_icon="🤖", layout="wide")

st.title("🤖 Auto Trader")
st.caption(
    "A persistent paper portfolio that scans, signals, risk-checks and "
    "trades by rules · Simulated money only · No live orders"
)


# =========================================================
# ACCOUNT (saved to data/paper_account.json)
# =========================================================

def load_account() -> PaperAccount:
    return PaperAccount.load_or_create(ACCOUNT_PATH)


if not ACCOUNT_PATH.exists():
    st.info("No paper account yet. Choose a starting balance to create one.")
    new_cash = st.number_input(
        "Starting paper cash ($)",
        min_value=100.0,
        max_value=1_000_000.0,
        value=10_000.0,
        step=500.0,
        key="new_account_cash",
    )

    if st.button("Create paper account", type="primary"):
        PaperAccount(starting_cash=float(new_cash)).save(ACCOUNT_PATH)
        st.rerun()

    st.stop()

try:
    load_account()
except AccountFileError as exc:
    st.error(f"The saved account file could not be read: {exc}")

    if st.button("Back up the unreadable file and start fresh"):
        back_up_corrupt_file(ACCOUNT_PATH)
        st.rerun()

    st.stop()


# =========================================================
# IS THE DAY-TRADING RUNNER ALREADY RUNNING?
# =========================================================

runner = lock_holder(LOCK_PATH)
read_only = runner is not None

if read_only:
    st.info(
        f"The constant day-trading runner (process {runner['pid']}) is running "
        "on this account, so this page is read-only and refreshes every 15 "
        "seconds. Stop the runner to change settings or run cycles here."
    )


# =========================================================
# SETTINGS
# =========================================================

with st.expander("⚙️ Strategy, universe and costs", expanded=True):
    c1, c2, c3 = st.columns(3)

    scan_source = c1.radio(
        "What to scan",
        [PRESET, WHOLE_MARKET],
        index=0,
        key="auto_scan_source",
        help="The whole-market screener looks at every US-listed stock (about 5,000) "
        "for names rising on unusually heavy volume. The first scan takes a few minutes.",
    )
    universe_name = c1.selectbox(
        "Stock group",
        list_universes(),
        format_func=lambda name: name.replace("_", " ").title(),
        key="auto_universe",
        disabled=scan_source != PRESET,
    )
    top_n = c1.number_input(
        "Top stocks to consider",
        min_value=1,
        max_value=50,
        value=5 if scan_source == PRESET else 15,
        step=1,
        key=f"auto_top_n_{scan_source}",
        help="Only the strongest are eligible for new buys.",
    )
    screener_min_price = c1.number_input(
        "Whole market: minimum price ($)", min_value=0.5, max_value=1000.0,
        value=1.0, step=0.5, key="auto_scr_price",
        disabled=scan_source != WHOLE_MARKET,
    )
    screener_min_volume = c1.number_input(
        "Whole market: minimum average daily shares", min_value=10_000, max_value=50_000_000,
        value=300_000, step=50_000, key="auto_scr_volume",
        disabled=scan_source != WHOLE_MARKET,
        help="Keeps out stocks too thinly traded to buy and sell realistically.",
    )
    extra_symbols = c1.text_input(
        "Extra symbols (optional)",
        placeholder="e.g. SOFI, F",
        key="auto_extra",
    )

    strategy_key = c2.selectbox(
        "Strategy",
        list(STRATEGIES),
        format_func=lambda key: STRATEGIES[key].label,
        key="auto_strategy",
    )
    c2.caption(STRATEGIES[strategy_key].description)
    interval = c2.selectbox(
        "Candle size",
        SUPPORTED_AUTO_INTERVALS,
        key="auto_interval",
        help="1d uses daily candles. Intraday sizes need the market to be open to produce new candles.",
    )
    period = c2.selectbox(
        "History window",
        ["6mo", "1y", "2y"] if interval == "1d" else ["5d", "1mo"],
        index=1 if interval == "1d" else 0,
        key=f"auto_period_{interval}",
    )

    slippage_bps = c3.number_input(
        "Slippage (basis points)", min_value=0.0, max_value=500.0,
        value=5.0, step=1.0, key="auto_slippage",
        help="5 bps = 0.05%. Buys fill a bit higher, sells a bit lower.",
    )
    commission_trade = c3.number_input(
        "Commission per trade ($)", min_value=0.0, max_value=100.0,
        value=0.0, step=0.5, key="auto_comm_trade",
    )
    commission_share = c3.number_input(
        "Commission per share ($)", min_value=0.0, max_value=1.0,
        value=0.0, step=0.005, format="%.3f", key="auto_comm_share",
    )

with st.expander("🛡️ Risk limits"):
    r1, r2, r3, r4 = st.columns(4)

    max_trade_value = r1.number_input(
        "Max $ per buy", min_value=10.0, max_value=100_000.0,
        value=1_000.0, step=100.0, key="auto_max_trade",
    )
    max_position_pct = r1.number_input(
        "Max % of equity per stock", min_value=1.0, max_value=100.0,
        value=10.0, step=1.0, key="auto_max_pos",
    )
    max_open = r2.number_input(
        "Max open positions", min_value=1, max_value=50,
        value=5, step=1, key="auto_max_open",
    )
    cash_reserve_pct = r2.number_input(
        "Cash to keep in reserve (%)", min_value=0.0, max_value=95.0,
        value=20.0, step=5.0, key="auto_reserve",
    )
    daily_loss_pct = r3.number_input(
        "Stop buying after a daily loss of (%)", min_value=0.5, max_value=100.0,
        value=3.0, step=0.5, key="auto_daily_loss",
    )
    unlimited_trades = r3.checkbox(
        "Unlimited trades per day", value=False, key="auto_unlimited",
    )
    max_trades_day = r3.number_input(
        "Max trades per day", min_value=1, max_value=100_000,
        value=20, step=1, key="auto_max_trades", disabled=unlimited_trades,
    )
    stop_loss_pct = r4.number_input(
        "Stop-loss (% below cost)", min_value=0.5, max_value=99.0,
        value=7.0, step=0.5, key="auto_stop",
    )
    take_profit_pct = r4.number_input(
        "Take-profit (% above cost, 0 = off)", min_value=0.0, max_value=500.0,
        value=15.0, step=1.0, key="auto_take",
    )
    flatten_minutes = r4.number_input(
        "Close everything this many minutes before the close (0 = off)",
        min_value=0, max_value=120, value=0, step=5, key="auto_flatten",
        help="Day trading: sells all positions near 4:00 pm ET and stops new buys.",
    )
    cooldown_minutes = r4.number_input(
        "Wait this many minutes before re-buying a stock just sold",
        min_value=0.0, max_value=240.0, value=0.0, step=5.0, key="auto_cooldown",
    )

with st.expander("🧠 AI second opinion (optional)"):
    if not os.environ.get("ANTHROPIC_API_KEY"):
        try:
            secret_key = st.secrets.get("ANTHROPIC_API_KEY")
        except Exception:
            secret_key = None

        if secret_key:
            os.environ["ANTHROPIC_API_KEY"] = secret_key

    key_present = bool(os.environ.get("ANTHROPIC_API_KEY"))
    use_ai = st.checkbox(
        "Let Claude review each proposed buy",
        value=False,
        key="auto_use_ai",
        disabled=not key_present,
    )
    ai_confidence = st.slider(
        "Block a buy when Claude is bearish with at least this confidence",
        0.3, 0.95, 0.6, 0.05, key="auto_ai_conf",
    )
    ai_fail_open = st.checkbox(
        "If the AI is unavailable, allow the buy anyway",
        value=False,
        key="auto_ai_open",
    )
    st.caption(
        "The AI can only block a buy. It never starts, sizes or sells a "
        "trade, and it sees numbers only (no news). API usage is billed "
        "separately from a claude.ai subscription."
    )

    if not key_present:
        st.info(
            "Set an ANTHROPIC_API_KEY environment variable (in Codespaces: "
            "a repository/user secret) to enable this. Never commit the key."
        )


def build_settings():
    limits = RiskLimits(
        max_trade_value=float(max_trade_value),
        max_position_pct=float(max_position_pct) / 100,
        max_open_positions=int(max_open),
        min_cash_reserve_pct=float(cash_reserve_pct) / 100,
        max_daily_loss_pct=float(daily_loss_pct) / 100,
        max_trades_per_day=None if unlimited_trades else int(max_trades_day),
        stop_loss_pct=float(stop_loss_pct) / 100,
        take_profit_pct=(float(take_profit_pct) / 100) if take_profit_pct > 0 else None,
    )
    costs = CostModel(
        commission_per_trade=float(commission_trade),
        commission_per_share=float(commission_share),
        slippage_bps=float(slippage_bps),
    )
    config = AutoTraderConfig(
        strategy=strategy_key,
        interval=interval,
        period=period,
        use_ai=bool(use_ai),
        ai_min_confidence=float(ai_confidence),
        ai_fail_open=bool(ai_fail_open),
        flatten_minutes_before_close=int(flatten_minutes) or None,
        reentry_cooldown_minutes=float(cooldown_minutes),
    )
    return limits, costs, config


try:
    settings = build_settings()
except ValueError as exc:
    st.error(f"Check your settings: {exc}")
    st.stop()


# =========================================================
# RUN CONTROLS
# =========================================================

@st.cache_resource
def get_batch_source() -> BatchCandleSource:
    return BatchCandleSource()


@st.cache_resource
def get_screener(min_price: float, min_volume: float) -> ScreenerCache:
    config = ScreenerConfig(min_price=min_price, min_avg_volume=min_volume)

    def symbols() -> list[str]:
        return [item.symbol for item in load_symbols(SYMBOL_CACHE_PATH)]

    return ScreenerCache(config, symbols, get_candles_batch)


def candidate_symbols():
    """Return (symbols to watch, candle fetcher, slippage lookup)."""
    extras = [s.strip().upper() for s in extra_symbols.split(",") if s.strip()]

    if scan_source == WHOLE_MARKET:
        screener = get_screener(float(screener_min_price), float(screener_min_volume))
        reporter = ProgressBarReporter(st.progress)  # appears only if a scan actually runs

        try:
            picks = screener.candidates(int(top_n), progress=reporter)
        finally:
            reporter.clear()

        return (
            list(dict.fromkeys(picks + extras)),
            get_batch_source(),
            screener.slippage_for,
        )

    picks = select_candidates(universe_name, int(top_n))
    return list(dict.fromkeys(picks + extras)), None, None


def run_one_cycle():
    """Load the saved account, run one cycle, save, and keep the report."""
    limits, costs, config = settings
    account = load_account()
    account.cost_model = costs

    try:
        message = (
            "Scanning the whole market (the first scan takes a few minutes)..."
            if scan_source == WHOLE_MARKET
            else "Scanning and checking for signals..."
        )

        with st.spinner(message):
            candidates, fetcher, slippage_fn = candidate_symbols()
            options = {"candle_fetcher": fetcher} if fetcher is not None else {}
            trader = AutoTrader(
                account,
                limits=limits,
                config=config,
                store_path=ACCOUNT_PATH,
                slippage_fn=slippage_fn,
                **options,
            )
            report = trader.run_cycle(candidates)
    except Exception as exc:
        st.error(f"The cycle failed and nothing was changed: {exc}")
        return

    st.session_state["auto_report"] = {
        "report": report,
        "candidates": candidates,
    }


if read_only:
    run_clicked = False
    auto_on = False
    refresh_seconds = 15
else:
    b1, b2, b3 = st.columns([1, 1, 2])
    run_clicked = b1.button("▶ Run one cycle now", type="primary", use_container_width=True)
    auto_on = b2.checkbox(
        "Run automatically while this page is open",
        value=False,
        key="auto_run_enabled",
    )
    refresh_seconds = b3.selectbox(
        "Run every",
        [30, 60, 300, 900, 1800, 3600],
        index=1,
        format_func=lambda s: f"{s} seconds" if s < 60 else f"{s // 60} minute(s)",
        key="auto_run_every",
    )

    st.warning(
        "Automatic mode only runs while this page stays open in a browser tab. "
        "For constant day trading that keeps going on its own, run "
        "`python -m bot.day_trader` in a terminal instead (this page will then "
        "show its progress)."
    )

if run_clicked:
    run_one_cycle()


# =========================================================
# LIVE VIEW
# =========================================================

@st.fragment(run_every=refresh_seconds if (auto_on or read_only) else None)
def live_view():
    if auto_on and not read_only:
        run_one_cycle()

    account = load_account()
    limits, costs, _ = settings
    account.cost_model = costs

    equity = account.equity()
    pnl = account.profit_loss()

    m1, m2, m3, m4, m5, m6 = st.columns(6)
    m1.metric("Equity", f"${equity:,.2f}")
    m2.metric("Cash", f"${account.cash:,.2f}")
    m3.metric(
        "Total P&L", f"${pnl:,.2f}",
        delta=f"{pnl / account.starting_cash:+.2%}",
    )
    m4.metric("Realized P&L", f"${account.realized_pnl:,.2f}")
    m5.metric("Costs paid", f"${account.total_costs:,.2f}")
    m6.metric("Open positions", len(account.positions))

    stored = st.session_state.get("auto_report")

    if read_only:
        st.caption("Read-only: the runner is trading. Recent trades appear below.")
    elif stored is not None:
        report = stored["report"]

        if report.halted_reason:
            st.error(report.halted_reason)

        st.subheader("Last cycle")
        st.caption(
            f"{report.timestamp} · Watch list: "
            f"{', '.join(stored['candidates']) or 'none'} · "
            f"Trades made: {report.trades_made}"
        )

        frame = actions_frame(report)

        if not frame.empty:
            st.dataframe(frame, use_container_width=True, hide_index=True)
        else:
            st.info("Nothing to evaluate this cycle.")

        if report.errors:
            with st.expander(f"Data problems ({len(report.errors)})"):
                for symbol, message in report.errors.items():
                    st.write(f"**{symbol}**: {message}")
    elif not read_only:
        st.info("Click “Run one cycle now” to scan and trade.")

    st.subheader("Equity over time")
    curve = equity_frame(account)

    if len(curve) >= 2:
        st.line_chart(curve, y_label="Equity ($)")
    else:
        st.caption("The chart appears after two or more cycles.")

    st.subheader("Open positions")
    positions = positions_frame(account)

    if positions.empty:
        st.info("No open positions.")
    else:
        st.dataframe(positions, use_container_width=True, hide_index=True)

    st.subheader("Trade history")
    trades = trades_frame(account)

    if trades.empty:
        st.info("No trades yet.")
    else:
        st.dataframe(trades, use_container_width=True, hide_index=True)

    st.caption(
        "Paper simulation, not live trading. Fills use the latest price plus "
        "the slippage and commissions above. Yahoo Finance data can be "
        "delayed or wrong. Past results do not predict future performance."
    )


live_view()


# =========================================================
# RESET
# =========================================================

with st.expander("⚠️ Reset the paper account"):
    reset_cash = st.number_input(
        "New starting cash ($)", min_value=100.0, max_value=1_000_000.0,
        value=10_000.0, step=500.0, key="reset_cash",
    )
    confirm_reset = st.checkbox(
        "I understand this erases all positions and history",
        key="confirm_reset",
    )

    if st.button("Erase and start over", disabled=(not confirm_reset) or read_only):
        account = load_account()
        account.reset(float(reset_cash))
        account.save(ACCOUNT_PATH)
        st.session_state.pop("auto_report", None)
        st.rerun()
