from datetime import datetime, timedelta
import threading
import time
from zoneinfo import ZoneInfo

import pytest

from bot.intraday_data import IntradayCandle
from bot.market_screener import ScanState, ScreenerCache, ScreenerConfig, screen_symbols

NY = ZoneInfo("America/New_York")
START = datetime(2026, 11, 2, tzinfo=NY)
MIDDAY = datetime(2026, 12, 1, 12, 45, tzinfo=NY)


class Cancel(BaseException):
    """Stands in for Streamlit cancelling a run (not an ordinary Exception)."""


def daily(today_close):
    closes = [10.0] * 20 + [today_close]
    volumes = [1_000_000] * 21
    return [
        IntradayCandle(START + timedelta(days=i), c, c * 1.01, c * 0.99, c, v)
        for i, (c, v) in enumerate(zip(closes, volumes))
    ]


def fetcher_for(symbols, calls=None):
    """Every symbol is a stock in play, so each one passes the filters."""
    data = {symbol: daily(12.0) for symbol in symbols}

    def fetch(chunk, period, interval):
        if calls is not None:
            calls.append(list(chunk))

        return {s: data[s] for s in chunk if s in data}

    return fetch


def collect(events):
    return events.append


def steps(events):
    return [(e.batches_done, e.symbols_done) for e in events]


def test_events_come_before_the_first_batch_and_after_each_batch():
    symbols = list("ABCDEFG")  # 7 symbols, batches of 3 -> 3 batches
    events = []
    report = screen_symbols(
        symbols, ScreenerConfig(batch_size=3), fetcher_for(symbols),
        now=MIDDAY, progress=collect(events),
    )

    assert steps(events) == [(0, 0), (1, 3), (2, 6), (3, 7)]
    assert all(e.batches_total == 3 and e.symbols_total == 7 for e in events)
    assert [e.symbols_with_data for e in events] == [0, 3, 6, 7]
    assert events[-1].finished and not events[0].finished
    assert report.symbols_with_data == 7


def test_an_exact_multiple_of_the_batch_size_has_no_extra_batch():
    symbols = list("ABCD")
    events = []
    screen_symbols(symbols, ScreenerConfig(batch_size=2), fetcher_for(symbols),
                   now=MIDDAY, progress=collect(events))

    assert steps(events) == [(0, 0), (1, 2), (2, 4)]


def test_a_failed_batch_still_counts_as_done_so_the_bar_reaches_100_percent():
    symbols = list("ABCDEF")
    good = fetcher_for(symbols)
    calls = {"n": 0}

    def flaky(chunk, period, interval):
        calls["n"] += 1

        if calls["n"] == 2:
            raise RuntimeError("rate limited")

        return good(chunk, period, interval)

    events = []
    report = screen_symbols(symbols, ScreenerConfig(batch_size=2), flaky,
                            now=MIDDAY, progress=collect(events))

    assert steps(events) == [(0, 0), (1, 2), (2, 4), (3, 6)]
    assert [e.failed_batches for e in events] == [0, 0, 1, 1]
    assert events[-1].fraction == 1.0
    assert report.failed_batches == 1
    assert report.symbols_with_data == 4


def test_totals_count_each_symbol_once_after_cleaning():
    events = []
    screen_symbols(["a", "A", " b ", "", "  "], ScreenerConfig(batch_size=10),
                   fetcher_for(["A", "B"]), now=MIDDAY, progress=collect(events))

    assert events[0].symbols_total == 2
    assert steps(events) == [(0, 0), (1, 2)]


def test_an_empty_scan_reports_once_and_never_calls_the_fetcher():
    calls = []
    events = []
    report = screen_symbols([], ScreenerConfig(), fetcher_for([], calls),
                            now=MIDDAY, progress=collect(events))

    assert calls == []
    assert len(events) == 1
    assert events[0].finished and events[0].fraction == 1.0
    assert report.results == [] and report.symbols_requested == 0


def test_progress_does_not_change_what_the_scan_finds():
    symbols = list("ABCDEFGH")
    config = ScreenerConfig(batch_size=3)

    plain = screen_symbols(symbols, config, fetcher_for(symbols), now=MIDDAY)
    watched = screen_symbols(symbols, config, fetcher_for(symbols), now=MIDDAY, progress=lambda e: None)

    assert [r.symbol for r in plain.results] == [r.symbol for r in watched.results]
    assert plain.slippage_by_symbol == watched.slippage_by_symbol
    assert plain.symbols_with_data == watched.symbols_with_data
    assert plain.failed_batches == watched.failed_batches
    assert plain.timestamp == watched.timestamp


def test_a_broken_progress_callback_cannot_break_the_scan():
    symbols = list("ABCD")

    def broken(event):
        raise RuntimeError("bar exploded")

    report = screen_symbols(symbols, ScreenerConfig(batch_size=2), fetcher_for(symbols),
                            now=MIDDAY, progress=broken)

    assert report.symbols_with_data == 4


def test_a_cancellation_signal_stops_the_scan():
    symbols = list("ABCD")
    calls = []

    def cancel_after_first_batch(event):
        if event.batches_done == 1:
            raise Cancel()

    with pytest.raises(Cancel):
        screen_symbols(symbols, ScreenerConfig(batch_size=2), fetcher_for(symbols, calls),
                       now=MIDDAY, progress=cancel_after_first_batch)

    assert len(calls) == 1  # it stopped; the second batch was never requested


def test_batches_run_one_at_a_time_and_in_order():
    symbols = [f"S{i:02d}" for i in range(10)]
    active = {"now": 0, "max": 0}
    order = []

    def fetch(chunk, period, interval):
        active["now"] += 1
        active["max"] = max(active["max"], active["now"])
        order.append(list(chunk))
        time.sleep(0.01)
        active["now"] -= 1
        return {s: daily(12.0) for s in chunk}

    screen_symbols(symbols, ScreenerConfig(batch_size=3), fetch, now=MIDDAY, progress=lambda e: None)

    assert active["max"] == 1
    assert [s for chunk in order for s in chunk] == symbols


# ------------------------------- ScreenerCache -------------------------------


class Clock:
    def __init__(self):
        self.now = MIDDAY

    def __call__(self):
        return self.now


def make_cache(symbols, calls, batch_size=2, refresh_seconds=600, provider=None, fetch=None):
    clock = Clock()
    cache = ScreenerCache(
        ScreenerConfig(batch_size=batch_size, refresh_seconds=refresh_seconds),
        provider or (lambda: list(symbols)),
        fetch or fetcher_for(symbols, calls),
        clock=clock,
    )
    return cache, clock


def test_cache_reports_progress_when_it_scans_but_not_when_results_are_fresh():
    symbols = list("ABCD")
    cache, clock = make_cache(symbols, [])
    first, second = [], []

    assert cache.candidates(10, progress=collect(first)) == ["A", "B", "C", "D"]
    assert steps(first) == [(0, 0), (1, 2), (2, 4)]

    cache.candidates(10, progress=collect(second))  # served from the cache

    assert second == []  # no scan, so no bar

    clock.now += timedelta(minutes=11)
    third = []
    cache.get(progress=collect(third))

    assert steps(third) == [(0, 0), (1, 2), (2, 4)]  # stale again: scans again


def test_a_cancelled_scan_continues_where_it_stopped():
    symbols = list("ABCDEF")  # 3 batches of 2
    calls = []
    cache, clock = make_cache(symbols, calls)

    def cancel_after_first_batch(event):
        if event.batches_done == 1:
            raise Cancel()

    with pytest.raises(Cancel):
        cache.get(progress=cancel_after_first_batch)

    assert len(calls) == 1

    clock.now += timedelta(seconds=30)
    events = []
    report = cache.get(progress=collect(events))

    assert len(calls) == 3  # only batches 2 and 3 were fetched; batch 1 was not repeated
    assert steps(events) == [(1, 2), (2, 4), (3, 6)]
    assert events[0].resumed and "continuing" in events[0].describe()

    reference = screen_symbols(symbols, ScreenerConfig(batch_size=2), fetcher_for(symbols), now=MIDDAY)

    assert [r.symbol for r in report.results] == [r.symbol for r in reference.results]
    assert report.symbols_with_data == reference.symbols_with_data == 6
    assert report.symbols_requested == 6


def test_the_resumed_scan_keeps_the_original_start_time_for_every_batch():
    symbols = list("ABCD")
    cache, clock = make_cache(symbols, [])

    def cancel(event):
        if event.batches_done == 1:
            raise Cancel()

    with pytest.raises(Cancel):
        cache.get(progress=cancel)

    clock.now += timedelta(minutes=5)
    report = cache.get()

    assert report.timestamp == MIDDAY.isoformat()


def test_an_old_partial_scan_is_discarded_not_continued():
    symbols = list("ABCDEF")
    calls = []
    cache, clock = make_cache(symbols, calls, refresh_seconds=600)

    def cancel(event):
        if event.batches_done == 1:
            raise Cancel()

    with pytest.raises(Cancel):
        cache.get(progress=cancel)

    clock.now += timedelta(minutes=11)  # older than the refresh window
    events = []
    cache.get(progress=collect(events))

    assert len(calls) == 1 + 3  # started over from batch 1
    assert not events[0].resumed


def test_a_changed_symbol_list_starts_a_new_scan():
    current = {"symbols": list("ABCD")}
    calls = []
    cache, clock = make_cache(
        list("ABCDEFGH"), calls, provider=lambda: list(current["symbols"])
    )

    def cancel(event):
        if event.batches_done == 1:
            raise Cancel()

    with pytest.raises(Cancel):
        cache.get(progress=cancel)

    current["symbols"] = list("EFGH")
    events = []
    cache.get(progress=collect(events))

    assert not events[0].resumed
    assert steps(events) == [(0, 0), (1, 2), (2, 4)]


def test_an_ordinary_failure_discards_the_partial_scan():
    symbols = list("ABCD")
    good = fetcher_for(symbols)
    calls = []
    state = {"mode": "broken"}

    def fetch(chunk, period, interval):
        calls.append(list(chunk))

        if state["mode"] == "broken" and chunk == ["C", "D"]:
            return {"C": ["this is not a candle list"]}  # makes the metrics step fail

        return good(chunk, period, interval)

    cache, clock = make_cache(symbols, calls, fetch=fetch)

    with pytest.raises(Exception):
        cache.get()  # batch 1 fine, batch 2 blows up

    assert len(calls) == 2

    state["mode"] = "fixed"
    events = []
    cache.get(progress=collect(events))

    assert len(calls) == 2 + 2  # a clean restart from batch 1, not a resume
    assert not events[0].resumed


def test_two_sessions_never_scan_at_the_same_time():
    symbols = ["A", "B"]
    entered = threading.Event()
    release = threading.Event()
    calls = []
    good = fetcher_for(symbols)

    def slow_fetch(chunk, period, interval):
        calls.append(list(chunk))
        entered.set()
        release.wait(timeout=5)
        return good(chunk, period, interval)

    cache, _ = make_cache(symbols, calls, batch_size=10, fetch=slow_fetch)
    results = {}

    def session(name):
        results[name] = cache.get()

    first = threading.Thread(target=session, args=("first",))
    second = threading.Thread(target=session, args=("second",))
    first.start()
    assert entered.wait(timeout=5)  # the first scan is under way
    second.start()
    time.sleep(0.2)  # give the second session time to reach the cache
    release.set()
    first.join(timeout=5)
    second.join(timeout=5)

    assert not first.is_alive() and not second.is_alive()
    assert len(calls) == 1  # one scan served both sessions
    assert results["first"] is results["second"]


def test_scan_state_matching_and_batch_math():
    state = ScanState.new(list("ABCDE"), 2, MIDDAY)

    assert state.batches_total == 3
    assert state.matches(list("ABCDE"), 2)
    assert not state.matches(list("ABCDE"), 3)
    assert not state.matches(list("ABCD"), 2)
    assert ScanState.new([], 2, MIDDAY).batches_total == 0
