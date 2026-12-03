"""US stock-market session times (regular hours, New York time).

Regular hours are 9:30 a.m. to 4:00 p.m. Monday to Friday. Market holidays
are not listed: on a holiday Yahoo simply returns no new candles, so the bot
sees nothing new to trade and does nothing.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

MARKET_TZ = ZoneInfo("America/New_York")
SESSION_OPEN = time(9, 30)
SESSION_CLOSE = time(16, 0)
SESSION_MINUTES = 390


def _local(now: datetime) -> datetime:
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    return now.astimezone(MARKET_TZ)


def _bounds(day: date) -> tuple[datetime, datetime]:
    return (
        datetime.combine(day, SESSION_OPEN, tzinfo=MARKET_TZ),
        datetime.combine(day, SESSION_CLOSE, tzinfo=MARKET_TZ),
    )


def is_market_open(now: datetime) -> bool:
    local = _local(now)

    if local.weekday() >= 5:
        return False

    opens, closes = _bounds(local.date())
    return opens <= local < closes


def minutes_to_close(now: datetime) -> float | None:
    """Minutes until the close, or None when the market is not open."""
    if not is_market_open(now):
        return None

    local = _local(now)
    return (_bounds(local.date())[1] - local).total_seconds() / 60


def in_flatten_window(now: datetime, minutes: float) -> bool:
    """True during the last `minutes` minutes of the session."""
    remaining = minutes_to_close(now)
    return remaining is not None and remaining <= minutes


def session_fraction(now: datetime) -> float:
    """How much of the current session has passed (0 to 1).

    Outside the session this is 1.0, because the most recent session is
    complete. Used to judge whether today's volume is running ahead of normal.
    """
    if not is_market_open(now):
        return 1.0

    local = _local(now)
    opens, _ = _bounds(local.date())
    return (local - opens).total_seconds() / 60 / SESSION_MINUTES


def next_open(now: datetime) -> datetime:
    """The start of the next regular session (New York time)."""
    local = _local(now)
    day = local.date()
    opens, _ = _bounds(day)

    if local.weekday() < 5 and local < opens:
        return opens

    day += timedelta(days=1)

    while day.weekday() >= 5:
        day += timedelta(days=1)

    return _bounds(day)[0]


def seconds_until_open(now: datetime) -> float:
    if is_market_open(now):
        return 0.0

    return max((next_open(now) - _local(now)).total_seconds(), 0.0)
