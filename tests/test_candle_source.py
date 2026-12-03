from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from bot.candle_source import (
    _frame_to_candles,
    drop_incomplete,
    is_candle_complete,
)
from bot.intraday_data import IntradayCandle

NY = ZoneInfo("America/New_York")


def candle(ts):
    return IntradayCandle(ts, 10.0, 11.0, 9.0, 10.5, 100)


def test_intraday_candle_completes_after_its_window():
    start = datetime(2026, 12, 1, 10, 0, tzinfo=NY)

    assert not is_candle_complete(start, "5m", start + timedelta(minutes=4, seconds=59))
    assert is_candle_complete(start, "5m", start + timedelta(minutes=5))
    assert is_candle_complete(start, "1h", start + timedelta(hours=1))


def test_daily_candle_completes_after_market_close():
    day = datetime(2026, 12, 1, 0, 0, tzinfo=NY)

    assert not is_candle_complete(day, "1d", datetime(2026, 12, 1, 15, 59, tzinfo=NY))
    assert is_candle_complete(day, "1d", datetime(2026, 12, 1, 16, 0, tzinfo=NY))
    assert is_candle_complete(day, "1d", datetime(2026, 12, 2, 9, 0, tzinfo=NY))


def test_naive_timestamps_are_treated_as_new_york_and_now_as_utc():
    day = datetime(2026, 12, 1)
    after_close_utc = datetime(2026, 12, 1, 22, 0)  # 17:00 New York

    assert is_candle_complete(day, "1d", after_close_utc)


def test_drop_incomplete_removes_the_forming_candle_and_sorts():
    base = datetime(2026, 12, 1, 10, 0, tzinfo=NY)
    candles = [candle(base + timedelta(minutes=5 * i)) for i in (2, 0, 1)]
    now = base + timedelta(minutes=12)  # candle at +10m is still forming

    kept = drop_incomplete(candles, "5m", now)

    assert [c.timestamp for c in kept] == [base, base + timedelta(minutes=5)]


def test_unsupported_interval_is_rejected():
    with pytest.raises(ValueError, match="Unsupported interval"):
        is_candle_complete(datetime(2026, 12, 1, tzinfo=NY), "3m")


def test_frame_conversion_skips_bad_rows():
    index = pd.DatetimeIndex(
        ["2026-11-30", "2026-12-01", "2026-12-02"], tz="America/New_York"
    )
    frame = pd.DataFrame(
        {
            "Open": [10.0, 10.0, 10.0],
            "High": [11.0, 9.0, 11.0],  # middle row: high below low
            "Low": [9.0, 9.5, 9.0],
            "Close": [10.5, 10.0, float("nan")],  # last row: NaN close
            "Volume": [1000, 500, 200],
        },
        index=index,
    )

    candles = _frame_to_candles(frame)

    assert len(candles) == 1
    assert candles[0].close == 10.5
    assert candles[0].volume == 1000


def test_frame_conversion_errors():
    with pytest.raises(ValueError, match="No candle data"):
        _frame_to_candles(pd.DataFrame())

    with pytest.raises(ValueError, match="missing columns"):
        _frame_to_candles(pd.DataFrame({"Close": [1.0]}, index=pd.DatetimeIndex(["2026-12-01"])))


# ----------------------- batch downloads -----------------------

from bot.candle_source import BatchCandleSource, _frames_by_symbol, get_candles_batch


def make_frame(symbols, rows=3, fields_first=False, bad=()):
    index = pd.DatetimeIndex(
        ["2026-11-30", "2026-12-01", "2026-12-02"][:rows], tz="America/New_York"
    )
    columns = {}

    for symbol in symbols:
        base = 10.0

        for field, value in (("Open", base), ("High", base + 1), ("Low", base - 1), ("Close", base + 0.5), ("Volume", 1000)):
            series = [value] * rows

            if symbol in bad:
                series = [float("nan")] * rows

            columns[(field, symbol) if fields_first else (symbol, field)] = series

    return pd.DataFrame(columns, index=index)


def test_frames_split_by_symbol_for_either_column_order():
    for fields_first in (False, True):
        frame = make_frame(["AAA", "BBB"], fields_first=fields_first)
        parts = _frames_by_symbol(frame, ["AAA", "BBB", "MISSING"])

        assert set(parts) == {"AAA", "BBB"}
        assert list(parts["AAA"].columns) == ["Open", "High", "Low", "Close", "Volume"]


def test_single_ticker_frame_without_ticker_level():
    flat = make_frame(["AAA"])[("AAA")]

    assert set(_frames_by_symbol(flat, ["AAA"])) == {"AAA"}
    assert _frames_by_symbol(flat, ["AAA", "BBB"]) == {}


def test_batch_fetch_leaves_out_symbols_with_no_data():
    frame = make_frame(["AAA", "BBB", "DEAD"], bad=("DEAD",))
    result = get_candles_batch(["aaa", "bbb", "dead", "gone"], downloader=lambda t, p, i: frame)

    assert set(result) == {"AAA", "BBB"}
    assert result["AAA"][0].close == 10.5
    assert get_candles_batch([], downloader=lambda t, p, i: frame) == {}


def test_batch_source_prefetches_then_serves_from_cache():
    frame = make_frame(["AAA", "BBB"])
    downloads, singles = [], []
    clock = {"t": 0.0}

    def downloader(tickers, period, interval):
        downloads.append(list(tickers))
        return frame

    def single(symbol, period, interval):
        singles.append(symbol)
        return ["single"]

    source = BatchCandleSource(downloader, chunk_size=2, ttl_seconds=30, clock=lambda: clock["t"], single_fetcher=single)
    source.prefetch(["AAA", "BBB", "GONE"], "5d", "5m")

    assert downloads == [["AAA", "BBB"], ["GONE"]]  # chunked

    assert source("aaa", "5d", "5m")[0].close == 10.5
    assert singles == []

    with pytest.raises(ValueError, match="no data"):
        source("GONE", "5d", "5m")  # known-missing: no slow retry

    clock["t"] = 100.0  # cache expired
    assert source("AAA", "5d", "5m") == ["single"]
    assert source("OTHER", "5d", "5m") == ["single"]  # never prefetched
    assert singles == ["AAA", "OTHER"]


def test_batch_source_survives_a_failed_download():
    def downloader(tickers, period, interval):
        raise RuntimeError("rate limited")

    source = BatchCandleSource(downloader, single_fetcher=lambda s, p, i: ["fallback"])
    source.prefetch(["AAA"], "5d", "5m")  # must not raise

    assert source("AAA", "5d", "5m") == ["fallback"]
