from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from bot.intraday_data import IntradayCandle
from bot.market_screener import (
    ScreenerCache,
    ScreenerConfig,
    compute_metrics,
    estimate_slippage_bps,
    passes_filters,
    screen_symbols,
)

NY = ZoneInfo("America/New_York")
START = datetime(2026, 11, 2, tzinfo=NY)
# 12:45 New York on a Tuesday: exactly half the session has passed.
MIDDAY = datetime(2026, 12, 1, 12, 45, tzinfo=NY)
AFTER_CLOSE = datetime(2026, 12, 1, 18, 0, tzinfo=NY)


def daily(prior_closes, today_close, avg_volume=1_000_000, today_volume=1_000_000):
    closes = list(prior_closes) + [today_close]
    volumes = [avg_volume] * len(prior_closes) + [today_volume]
    return [
        IntradayCandle(START + timedelta(days=i), c, c * 1.01, c * 0.99, c, v)
        for i, (c, v) in enumerate(zip(closes, volumes))
    ]


def test_metrics_for_a_stock_in_play():
    candles = daily([10.0] * 20, 11.0, avg_volume=1_000_000, today_volume=1_000_000)
    result = compute_metrics("ABC", candles, MIDDAY)

    assert result.day_change_pct == pytest.approx(10.0)
    assert result.rvol == pytest.approx(2.0)  # 1M so far vs ~0.5M expected by midday
    assert result.avg_volume == 1_000_000
    assert result.avg_dollar_volume == pytest.approx(10_000_000)
    assert result.score > 0


def test_after_the_close_volume_is_compared_to_a_full_day():
    candles = daily([10.0] * 20, 11.0, today_volume=1_000_000)

    assert compute_metrics("ABC", candles, AFTER_CLOSE).rvol == pytest.approx(1.0)


def test_unusable_candles_give_none():
    assert compute_metrics("ABC", daily([10.0] * 3, 11.0), MIDDAY) is None

    no_volume = [IntradayCandle(START + timedelta(days=i), 10, 11, 9, 10, None) for i in range(25)]

    assert compute_metrics("ABC", no_volume, MIDDAY) is None


def test_slippage_estimates_get_worse_for_thin_and_cheap_stocks():
    liquid = estimate_slippage_bps(200.0, 500_000_000)
    thin = estimate_slippage_bps(20.0, 3_000_000)
    penny = estimate_slippage_bps(1.5, 3_000_000)

    assert liquid == 5.0
    assert thin == 25.0
    assert penny > thin  # one cent is a big slice of a $1.50 stock


def test_filters():
    config = ScreenerConfig()
    good = compute_metrics("GOOD", daily([10.0] * 20, 11.0), MIDDAY)
    assert passes_filters(good, config)

    falling = compute_metrics("DOWN", daily([10.0] * 20, 9.0), MIDDAY)
    assert not passes_filters(falling, config)  # long-only

    cheap = compute_metrics("CHEAP", daily([0.5] * 20, 0.6), MIDDAY)
    assert not passes_filters(cheap, config)  # under $1

    thin = compute_metrics("THIN", daily([10.0] * 20, 11.0, avg_volume=50_000, today_volume=100_000), MIDDAY)
    assert not passes_filters(thin, config)  # too little volume

    quiet = compute_metrics("QUIET", daily([10.0] * 20, 10.5, today_volume=100_000), MIDDAY)
    assert not passes_filters(quiet, config)  # volume not running above normal

    assert not passes_filters(good, ScreenerConfig(max_price=10.5))


def test_screen_ranks_best_first_and_remembers_slippage_for_everything():
    data = {
        "SLOW": daily([10.0] * 20, 10.3),
        "FAST": daily([10.0] * 20, 12.0),
        "DOWN": daily([10.0] * 20, 9.0),
        "JUNK": daily([10.0] * 3, 11.0),
    }
    batches = []

    def fetcher(symbols, period, interval):
        batches.append(list(symbols))
        return {s: data[s] for s in symbols if s in data}

    report = screen_symbols(
        ["slow", "fast", "down", "junk", "gone"],
        ScreenerConfig(batch_size=2),
        fetcher,
        now=MIDDAY,
    )

    assert [r.symbol for r in report.results] == ["FAST", "SLOW"]
    assert set(report.slippage_by_symbol) == {"SLOW", "FAST", "DOWN"}
    assert report.symbols_requested == 5
    assert report.symbols_with_data == 4
    assert len(batches) == 3  # 5 symbols in batches of 2


def test_a_failed_batch_is_counted_not_fatal():
    calls = {"n": 0}

    def fetcher(symbols, period, interval):
        calls["n"] += 1

        if calls["n"] == 1:
            raise RuntimeError("rate limited")

        return {"B": daily([10.0] * 20, 12.0)}

    report = screen_symbols(["A", "B"], ScreenerConfig(batch_size=1), fetcher, now=MIDDAY)

    assert report.failed_batches == 1
    assert [r.symbol for r in report.results] == ["B"]


def test_cache_refreshes_only_when_stale_and_survives_failures():
    clock = {"now": MIDDAY}
    fetches = {"n": 0, "fail": False}

    def fetcher(symbols, period, interval):
        fetches["n"] += 1

        if fetches["fail"]:
            raise RuntimeError("down")

        return {"FAST": daily([10.0] * 20, 12.0)}

    cache = ScreenerCache(
        ScreenerConfig(refresh_seconds=600),
        lambda: ["FAST"],
        fetcher,
        clock=lambda: clock["now"],
    )

    assert cache.candidates(5) == ["FAST"]
    assert cache.slippage_for("fast") is not None

    clock["now"] = MIDDAY + timedelta(minutes=5)
    cache.get()
    assert fetches["n"] == 1  # still fresh

    clock["now"] = MIDDAY + timedelta(minutes=11)
    fetches["fail"] = True

    assert cache.candidates(5) == ["FAST"]  # keeps the previous screen
    assert fetches["n"] == 2
    assert cache.last_error


def test_cache_raises_if_the_very_first_scan_fails():
    def fetcher(symbols, period, interval):
        raise RuntimeError("down")

    cache = ScreenerCache(ScreenerConfig(), lambda: ["A"], fetcher)

    # A failed batch is counted, not raised, so the screen is simply empty.
    assert cache.candidates(5) == []

    def bad_provider():
        raise RuntimeError("no symbol list")

    broken = ScreenerCache(ScreenerConfig(), bad_provider, fetcher)

    with pytest.raises(RuntimeError):
        broken.get()


def test_config_validation():
    with pytest.raises(ValueError):
        ScreenerConfig(min_price=-1)

    with pytest.raises(ValueError):
        ScreenerConfig(min_price=5, max_price=2)

    with pytest.raises(ValueError):
        ScreenerConfig(batch_size=0)
