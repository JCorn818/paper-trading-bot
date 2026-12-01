from bot.market_scanner import ScanFailure, ScanReport, ScanResult
from bot.scanner_display import (
    FAILURE_COLUMNS,
    RESULT_COLUMNS,
    failures_frame,
    results_frame,
)


def make_result(symbol, score, price=100.0, volume=1000.0):
    return ScanResult(
        symbol=symbol,
        score=score,
        latest_price=price,
        change_percent=score,
        average_volume=volume,
    )


def test_results_frame_keeps_scanner_order_and_adds_ranks():
    report = ScanReport(
        results=[make_result("BBB", 20.0), make_result("AAA", 5.0)],
        failures=[],
        symbols_received=2,
        symbols_scanned=2,
    )

    frame = results_frame(report)

    assert list(frame.columns) == RESULT_COLUMNS
    assert list(frame["Rank"]) == [1, 2]
    assert list(frame["Symbol"]) == ["BBB", "AAA"]


def test_results_frame_rounds_for_display():
    report = ScanReport(
        results=[make_result("AAA", 12.3456, price=101.239, volume=1234.6)],
        failures=[],
        symbols_received=1,
        symbols_scanned=1,
    )

    row = results_frame(report).iloc[0]

    assert row["Momentum Score"] == 12.35
    assert row["Latest Price ($)"] == 101.24
    assert row["Change (%)"] == 12.35
    assert row["Avg Daily Volume"] == 1235


def test_results_frame_does_not_change_the_report():
    original = make_result("AAA", 12.3456)
    report = ScanReport(
        results=[original],
        failures=[],
        symbols_received=1,
        symbols_scanned=1,
    )

    results_frame(report)

    assert report.results[0].score == 12.3456


def test_results_frame_is_empty_with_columns_when_no_results():
    report = ScanReport(
        results=[],
        failures=[],
        symbols_received=0,
        symbols_scanned=0,
    )

    frame = results_frame(report)

    assert frame.empty
    assert list(frame.columns) == RESULT_COLUMNS


def test_failures_frame_lists_symbols_and_reasons():
    report = ScanReport(
        results=[],
        failures=[
            ScanFailure("BAD", "Data unavailable"),
            ScanFailure("AAA", "Duplicate symbol"),
        ],
        symbols_received=2,
        symbols_scanned=0,
    )

    frame = failures_frame(report)

    assert list(frame.columns) == FAILURE_COLUMNS
    assert list(frame["Symbol"]) == ["BAD", "AAA"]
    assert list(frame["Reason"]) == ["Data unavailable", "Duplicate symbol"]


def test_failures_frame_is_empty_with_columns_when_no_failures():
    report = ScanReport(
        results=[make_result("AAA", 1.0)],
        failures=[],
        symbols_received=1,
        symbols_scanned=1,
    )

    frame = failures_frame(report)

    assert frame.empty
    assert list(frame.columns) == FAILURE_COLUMNS
