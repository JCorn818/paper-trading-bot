from datetime import datetime, timedelta, timezone
import json

import pytest

from bot.symbol_directory import (
    SymbolDirectoryError,
    load_symbols,
    parse_nasdaq_listed,
    parse_other_listed,
)

NASDAQ = """Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares
AAPL|Apple Inc. - Common Stock|Q|N|N|100|N|N
TEST|Test Co - Common Stock|Q|Y|N|100|N|N
BANK|Bankrupt Corp - Common Stock|S|N|Q|100|N|N
SMLL|Smallcap Inc. - Common Stock|S|N|N|100|N|N
WARR|Foo Acquisition Corp - Warrants|S|N|N|100|N|N
FOOWW|Foo Acquisition Corp - Warrants|S|N|N|100|N|N
UNTS|Foo Acquisition Corp - Units|S|N|N|100|N|N
QQQ|Invesco QQQ Trust, Series 1|G|N|N|100|Y|N
BRK.B|Berkshire Hathaway Class B|Q|N|N|100|N|N
PFDX|Some Corp 6.5% Preferred Stock|Q|N|N|100|N|N
File Creation Time: 1202202612:00|||||||
"""

OTHER = """ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol
F|Ford Motor Company Common Stock|N|F|N|100|N|F
SPY|SPDR S&P 500 ETF Trust|P|SPY|Y|100|N|SPY
ZTST|Test Issue Corp Common Stock|N|ZTST|N|100|Y|ZTST
NOTE|Foo Financial 5.25% Notes due 2030|N|NOTE|N|100|N|NOTE
File Creation Time: 1202202612:00|||||||
"""


def names(symbols):
    return [s.symbol for s in symbols]


def test_parse_nasdaq_listed_filters_junk():
    symbols = parse_nasdaq_listed(NASDAQ)

    assert names(symbols) == ["AAPL", "SMLL", "QQQ"]
    assert [s.etf for s in symbols] == [False, False, True]


def test_parse_other_listed_filters_junk():
    symbols = parse_other_listed(OTHER)

    assert names(symbols) == ["F", "SPY"]
    assert symbols[0].exchange == "N"
    assert symbols[1].etf is True


def make_fetcher(calls):
    def fetcher(url):
        calls.append(url)
        return NASDAQ if "nasdaqlisted" in url else OTHER

    return fetcher


def pad(text, count=120):
    """Add enough extra plain stocks to pass the 'list looks too small' check."""
    extra = "\n".join(
        f"AA{chr(65 + i // 26)}{chr(65 + i % 26)}|Extra {i} Inc. Common Stock|Q|N|N|100|N|N"
        for i in range(count)
    )
    return text.replace("File Creation Time", extra + "\nFile Creation Time", 1)


def test_load_symbols_downloads_then_uses_fresh_cache(tmp_path):
    cache = tmp_path / "symbols.json"
    calls = []
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    def fetcher(url):
        calls.append(url)
        return pad(NASDAQ) if "nasdaqlisted" in url else OTHER

    first = load_symbols(cache, fetcher=fetcher, now=now)

    assert "AAPL" in names(first) and "F" in names(first)
    assert "SPY" not in names(first) and "QQQ" not in names(first)  # ETFs off by default
    assert cache.exists() and len(calls) == 2

    again = load_symbols(cache, fetcher=fetcher, now=now + timedelta(hours=2))

    assert len(calls) == 2  # served from cache
    assert names(again) == names(first)

    with_etfs = load_symbols(cache, include_etfs=True, fetcher=fetcher, now=now)

    assert "SPY" in names(with_etfs)


def test_stale_cache_is_refreshed_and_failure_falls_back_to_it(tmp_path):
    cache = tmp_path / "symbols.json"
    now = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    ok = lambda url: pad(NASDAQ) if "nasdaqlisted" in url else OTHER
    load_symbols(cache, fetcher=ok, now=now)

    def broken(url):
        raise OSError("offline")

    later = now + timedelta(days=3)
    symbols = load_symbols(cache, fetcher=broken, now=later)

    assert "AAPL" in names(symbols)  # stale cache beats nothing


def test_no_cache_and_no_network_raises(tmp_path):
    def broken(url):
        raise OSError("offline")

    with pytest.raises(SymbolDirectoryError):
        load_symbols(tmp_path / "symbols.json", fetcher=broken)


def test_too_small_download_is_rejected(tmp_path):
    with pytest.raises(SymbolDirectoryError, match="too small"):
        load_symbols(tmp_path / "s.json", fetcher=make_fetcher([]))


def test_https_failure_falls_back_to_http(tmp_path):
    calls = []

    def fetcher(url):
        calls.append(url)

        if url.startswith("https"):
            raise OSError("tls problem")

        return pad(NASDAQ) if "nasdaqlisted" in url else OTHER

    symbols = load_symbols(tmp_path / "s.json", fetcher=fetcher)

    assert "AAPL" in names(symbols)
    assert any(url.startswith("http://") for url in calls)
