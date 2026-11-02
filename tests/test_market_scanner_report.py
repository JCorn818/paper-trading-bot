import pandas as pd

from bot.market_scanner import scan_stocks_detailed


def make_history(prices):
    return pd.DataFrame({
        "Close": prices,
        "Volume": [1000] * len(prices),
    })


def test_detailed_scan_reports_successful_results():
    histories = {
        "AAA": make_history([10, 12]),
        "BBB": make_history([20, 21]),
    }

    report = scan_stocks_detailed(
        ["AAA", "BBB"],
        history_fetcher=lambda symbol: histories[symbol],
    )

    assert len(report.results) == 2
    assert report.symbols_received == 2
    assert report.symbols_scanned == 2
    assert report.symbols_skipped == 0
    assert report.results[0].symbol == "AAA"


def test_detailed_scan_reports_fetch_failure():
    def failing_fetcher(symbol):
        raise ValueError("Market data unavailable")

    report = scan_stocks_detailed(
        ["AAA"],
        history_fetcher=failing_fetcher,
    )

    assert report.symbols_scanned == 0
    assert report.symbols_skipped == 1
    assert report.failures[0].symbol == "AAA"
    assert report.failures[0].reason == "Market data unavailable"


def test_detailed_scan_reports_duplicate_symbols():
    histories = {"AAA": make_history([10, 12])}

    report = scan_stocks_detailed(
        ["AAA", "aaa"],
        history_fetcher=lambda symbol: histories[symbol],
    )

    assert report.symbols_received == 2
    assert report.symbols_scanned == 1
    assert report.symbols_skipped == 1
    assert report.failures[0].reason == "Duplicate symbol"


def test_detailed_scan_reports_invalid_history():
    report = scan_stocks_detailed(
        ["AAA"],
        history_fetcher=lambda symbol: pd.DataFrame(),
    )

    assert report.symbols_scanned == 0
    assert report.symbols_skipped == 1
    assert "invalid" in report.failures[0].reason.lower()


def test_detailed_scan_reports_invalid_symbols():
    report = scan_stocks_detailed(
        ["", None, "AAA"],
        history_fetcher=lambda symbol: make_history([10, 12]),
    )

    assert report.symbols_received == 3
    assert report.symbols_scanned == 1
    assert report.symbols_skipped == 2