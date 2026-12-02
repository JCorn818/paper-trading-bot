from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from bot.intraday_data import IntradayCandle
from bot.run_auto_trader import build_parser, main
from bot.trading_account import PaperAccount

NY = ZoneInfo("America/New_York")


def fetcher(symbol, period, interval):
    start = datetime(2026, 1, 5, tzinfo=NY)
    closes = [100.0] * 25 + [130.0]
    return [
        IntradayCandle(start + timedelta(days=i), c, c + 0.5, c - 0.5, c, 100)
        for i, c in enumerate(closes)
    ]


def scanner(name):
    return SimpleNamespace(results=[SimpleNamespace(symbol="AAPL", score=5.0)])


def test_once_run_trades_and_saves_account(tmp_path, capsys=None):
    path = tmp_path / "acct.json"
    code = main(
        ["--once", "--account", str(path), "--universe", "banks"],
        candle_fetcher=fetcher,
        scanner=scanner,
    )
    account = PaperAccount.load(path)

    assert code == 0
    assert "AAPL" in account.positions


def test_watch_list_skips_the_scanner(tmp_path):
    path = tmp_path / "acct.json"

    def broken_scanner(name):
        raise AssertionError("scanner should not be used")

    code = main(
        ["--once", "--account", str(path), "--watch", "msft, aapl"],
        candle_fetcher=fetcher,
        scanner=broken_scanner,
    )

    assert code == 0
    assert set(PaperAccount.load(path).positions) == {"MSFT", "AAPL"}


def test_corrupt_account_file_returns_error_code(tmp_path):
    path = tmp_path / "acct.json"
    path.write_text("nope")

    assert main(["--once", "--account", str(path)], candle_fetcher=fetcher, scanner=scanner) == 1


def test_parser_defaults():
    args = build_parser().parse_args([])

    assert args.strategy == "ma_crossover"
    assert args.interval == "1d"
    assert args.top_n == 5
