import pandas as pd
import pytest

from bot.market_scanner import scan_universe


def history(closes):
    return pd.DataFrame({
        "Close": closes,
        "Volume": [1000] * len(closes),
    })


def test_scan_universe_scans_every_symbol_in_the_universe(monkeypatch):
    monkeypatch.setattr(
        "bot.market_scanner.get_universe",
        lambda name: ["AAA", "BBB", "CCC"],
    )
    datasets = {
        "AAA": history([100, 105]),
        "BBB": history([100, 120]),
        "CCC": history([100, 102]),
    }

    report = scan_universe(
        "anything",
        history_fetcher=lambda symbol: datasets[symbol],
    )

    assert [r.symbol for r in report.results] == ["BBB", "AAA", "CCC"]
    assert report.symbols_received == 3
    assert report.symbols_scanned == 3
    assert report.symbols_skipped == 0


def test_scan_universe_reports_failed_symbols(monkeypatch):
    monkeypatch.setattr(
        "bot.market_scanner.get_universe",
        lambda name: ["GOOD", "BAD"],
    )

    def fetcher(symbol):
        if symbol == "BAD":
            raise RuntimeError("Data unavailable")
        return history([100, 110])

    report = scan_universe("anything", history_fetcher=fetcher)

    assert [r.symbol for r in report.results] == ["GOOD"]
    assert [f.symbol for f in report.failures] == ["BAD"]
    assert report.symbols_received == 2


def test_scan_universe_uses_the_real_named_universe():
    seen = []

    def fetcher(symbol):
        seen.append(symbol)
        return history([100, 110])

    report = scan_universe("index_etfs", history_fetcher=fetcher)

    assert seen == ["SPY", "QQQ", "DIA", "IWM"]
    assert report.symbols_scanned == 4


def test_scan_universe_rejects_unknown_universe_without_fetching():
    def fetcher(symbol):
        raise AssertionError("fetcher should not be called")

    with pytest.raises(ValueError, match="Unknown universe"):
        scan_universe("nope", history_fetcher=fetcher)
