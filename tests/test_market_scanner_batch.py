
import pandas as pd

from bot.market_scanner import scan_stocks


def history(closes):
    return pd.DataFrame({
        "Close": closes,
        "Volume": [1000] * len(closes),
    })


def test_scan_stocks_ranks_valid_symbols():
    datasets = {
        "AAA": history([100, 105]),
        "BBB": history([100, 120]),
        "CCC": history([100, 102]),
    }

    results = scan_stocks(
        ["AAA", "BBB", "CCC"],
        history_fetcher=lambda symbol: datasets[symbol],
    )

    assert [result.symbol for result in results] == ["BBB", "AAA", "CCC"]


def test_scan_stocks_skips_duplicate_symbols():
    calls = []

    def fetcher(symbol):
        calls.append(symbol)
        return history([100, 110])

    results = scan_stocks(["aapl", "AAPL"], history_fetcher=fetcher)

    assert len(results) == 1
    assert calls == ["AAPL"]


def test_scan_stocks_continues_after_fetch_failure():
    def fetcher(symbol):
        if symbol == "BAD":
            raise RuntimeError("Data unavailable")
        return history([100, 110])

    results = scan_stocks(
        ["BAD", "GOOD"],
        history_fetcher=fetcher,
    )

    assert [result.symbol for result in results] == ["GOOD"]


def test_scan_stocks_skips_invalid_history():
    def fetcher(symbol):
        return pd.DataFrame({"Open": [10, 11]})

    assert scan_stocks(["AAA"], history_fetcher=fetcher) == []


def test_scan_stocks_handles_empty_symbol_list():
    assert scan_stocks([]) == []
