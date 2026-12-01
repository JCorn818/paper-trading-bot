"""Turn scanner reports into tables for the dashboard.

Numbers are rounded for display only; the scanner's own results are not
changed.
"""

import pandas as pd

from bot.market_scanner import ScanReport

RESULT_COLUMNS = [
    "Rank",
    "Symbol",
    "Momentum Score",
    "Latest Price ($)",
    "Change (%)",
    "Avg Daily Volume",
]

FAILURE_COLUMNS = ["Symbol", "Reason"]


def results_frame(report: ScanReport) -> pd.DataFrame:
    """Return ranked scan results as a table, best score first."""
    rows = [
        {
            "Rank": rank,
            "Symbol": result.symbol,
            "Momentum Score": round(result.score, 2),
            "Latest Price ($)": round(result.latest_price, 2),
            "Change (%)": round(result.change_percent, 2),
            "Avg Daily Volume": int(round(result.average_volume)),
        }
        for rank, result in enumerate(report.results, start=1)
    ]

    return pd.DataFrame(rows, columns=RESULT_COLUMNS)


def failures_frame(report: ScanReport) -> pd.DataFrame:
    """Return skipped symbols and the reason each was skipped."""
    rows = [
        {"Symbol": failure.symbol, "Reason": failure.reason}
        for failure in report.failures
    ]

    return pd.DataFrame(rows, columns=FAILURE_COLUMNS)
