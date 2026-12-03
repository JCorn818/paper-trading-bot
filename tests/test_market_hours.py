from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest

from bot.market_hours import (
    in_flatten_window,
    is_market_open,
    minutes_to_close,
    next_open,
    seconds_until_open,
    session_fraction,
)

NY = ZoneInfo("America/New_York")


def ny(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=NY)


# 2026-12-01 is a Tuesday; 2026-12-05 is a Saturday.


def test_open_and_closed_times():
    assert not is_market_open(ny(2026, 12, 1, 9, 29))
    assert is_market_open(ny(2026, 12, 1, 9, 30))
    assert is_market_open(ny(2026, 12, 1, 15, 59))
    assert not is_market_open(ny(2026, 12, 1, 16, 0))
    assert not is_market_open(ny(2026, 12, 5, 12, 0))  # Saturday


def test_utc_input_is_converted():
    # 15:00 UTC on Dec 1 is 10:00 in New York (market open).
    assert is_market_open(datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc))


def test_minutes_to_close_and_flatten_window():
    assert minutes_to_close(ny(2026, 12, 1, 15, 50)) == pytest.approx(10.0)
    assert minutes_to_close(ny(2026, 12, 1, 17, 0)) is None
    assert in_flatten_window(ny(2026, 12, 1, 15, 51), 10)
    assert not in_flatten_window(ny(2026, 12, 1, 15, 40), 10)
    assert not in_flatten_window(ny(2026, 12, 1, 17, 0), 10)


def test_session_fraction():
    assert session_fraction(ny(2026, 12, 1, 9, 30)) == pytest.approx(0.0)
    assert session_fraction(ny(2026, 12, 1, 12, 45)) == pytest.approx(0.5)
    assert session_fraction(ny(2026, 12, 1, 8, 0)) == 1.0  # previous session is complete
    assert session_fraction(ny(2026, 12, 1, 18, 0)) == 1.0
    assert session_fraction(ny(2026, 12, 5, 12, 0)) == 1.0


def test_next_open():
    assert next_open(ny(2026, 12, 1, 8, 0)) == ny(2026, 12, 1, 9, 30)
    assert next_open(ny(2026, 12, 1, 12, 0)) == ny(2026, 12, 2, 9, 30)
    assert next_open(ny(2026, 12, 4, 17, 0)) == ny(2026, 12, 7, 9, 30)  # Fri evening -> Monday
    assert next_open(ny(2026, 12, 5, 12, 0)) == ny(2026, 12, 7, 9, 30)  # Saturday


def test_seconds_until_open():
    assert seconds_until_open(ny(2026, 12, 1, 9, 0)) == pytest.approx(1800.0)
    assert seconds_until_open(ny(2026, 12, 1, 10, 0)) == 0.0
