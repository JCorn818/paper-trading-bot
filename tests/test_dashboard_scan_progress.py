"""Runs the real dashboard pages (with Streamlit's own test runner) to check
that the whole-market scan shows progress. Network access is faked, and the
page runs from a temporary copy so it can never touch your real data folder."""

from datetime import datetime, timedelta
from pathlib import Path
import shutil
import sys
from zoneinfo import ZoneInfo

import pytest

streamlit_testing = pytest.importorskip("streamlit.testing.v1")
AppTest = streamlit_testing.AppTest

import streamlit as st

from bot.intraday_data import IntradayCandle
from bot.scan_progress import ProgressBarReporter
from bot.symbol_directory import ListedSymbol
from bot.trading_account import PaperAccount

REAL_ROOT = Path(__file__).resolve().parents[1]
NY = ZoneInfo("America/New_York")
WHOLE_MARKET = "Whole US market (screener)"
SYMBOL_COUNT = 450  # the scanner uses batches of 200, so this is 3 batches


def fake_candles(interval):
    now = datetime.now(NY).replace(second=0, microsecond=0)

    if interval == "1d":
        closes, step = [10.0] * 21 + [11.5], timedelta(days=1)
    else:
        closes, step = [10.0] * 25 + [12.0], timedelta(minutes=5)

    start = now - step * len(closes)
    return [
        IntradayCandle(start + step * i, c, c + 0.1, c - 0.1, c,
                       1_000_000 if i < len(closes) - 1 else 2_000_000)
        for i, c in enumerate(closes)
    ]


def build_page_copy(tmp_path, page_name):
    root = tmp_path / "app"
    (root / "dashboard" / "pages").mkdir(parents=True)
    page = root / "dashboard" / "pages" / page_name
    shutil.copy(REAL_ROOT / "dashboard" / "pages" / page_name, page)

    for package in ("bot", "config"):
        shutil.copytree(REAL_ROOT / package, root / package,
                        ignore=shutil.ignore_patterns("__pycache__"))

    return root, page


@pytest.fixture
def fake_market(monkeypatch):
    symbols = [ListedSymbol(f"S{i:03d}", "x", "N", False) for i in range(SYMBOL_COUNT)] + [
        ListedSymbol("SPY", "SPDR", "N", False)
    ]
    fetches = []

    def fake_batch(requested, period="2mo", interval="1d", downloader=None):
        fetches.append(list(requested))
        return {s: fake_candles(interval) for s in requested}

    events = []

    class RecordingReporter(ProgressBarReporter):
        def __call__(self, progress):
            events.append(("event", progress))
            super().__call__(progress)

        def clear(self):
            events.append(("clear", None))
            super().clear()

    monkeypatch.setattr("bot.symbol_directory.load_symbols", lambda *a, **k: symbols)
    monkeypatch.setattr("bot.candle_source.get_candles_batch", fake_batch)
    monkeypatch.setattr("bot.scan_progress.ProgressBarReporter", RecordingReporter)
    saved_path = list(sys.path)
    st.cache_resource.clear()

    yield events, fetches

    sys.path[:] = saved_path
    st.cache_resource.clear()


def scan_events(events):
    return [item for kind, item in events if kind == "event"]


def check_scan_was_reported(events):
    seen = scan_events(events)

    assert seen, "no progress was reported"
    assert (seen[0].batches_done, seen[0].batches_total) == (0, 3)
    assert seen[0].symbols_total == SYMBOL_COUNT + 1
    assert [(e.batches_done, e.symbols_done) for e in seen] == [
        (0, 0), (1, 200), (2, 400), (3, SYMBOL_COUNT + 1),
    ]
    assert seen[-1].finished
    assert events[-1][0] == "clear"  # the bar is removed afterwards


def test_auto_trader_page_shows_progress_during_a_whole_market_scan(tmp_path, fake_market):
    events, fetches = fake_market
    root, page = build_page_copy(tmp_path, "1_Auto_Trader.py")
    PaperAccount(10_000.0).save(root / "data" / "paper_account.json")

    at = AppTest.from_file(str(page), default_timeout=60).run()
    assert not at.exception

    at.radio(key="auto_scan_source").set_value(WHOLE_MARKET).run()
    run_button = [b for b in at.button if "Run one cycle" in b.label][0]
    run_button.click().run()

    assert not at.exception
    assert not at.error
    check_scan_was_reported(events)

    # A second click inside the refresh window reuses the scan: no new bar.
    events.clear()
    [b for b in at.button if "Run one cycle" in b.label][0].click().run()

    assert not at.exception
    assert scan_events(events) == []


def test_compare_accounts_page_shows_progress_during_a_whole_market_scan(tmp_path, fake_market):
    events, fetches = fake_market
    root, page = build_page_copy(tmp_path, "2_Compare_Accounts.py")

    at = AppTest.from_file(str(page), default_timeout=60).run()
    assert not at.exception

    at.radio(key="cmp_scan").set_value(WHOLE_MARKET).run()
    at.button(key="cmp_run").click().run()

    assert not at.exception
    assert not at.error
    check_scan_was_reported(events)
