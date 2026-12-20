"""Business-day helpers. Timestamps are stored as naive UTC; reports are cut at the shop's local midnight."""
from datetime import date, datetime, time, timedelta
from typing import Optional, Tuple
from zoneinfo import ZoneInfo

from sqlalchemy import func

_DHAKA_OFFSET = timedelta(hours=6)


def utc_offset(tz_name: Optional[str], on: Optional[date] = None) -> timedelta:
    """UTC offset of the workspace timezone (Bangladesh has no daylight saving, so one offset per report is enough)."""
    name = tz_name or "Asia/Dhaka"
    if name == "Asia/Dhaka":
        return _DHAKA_OFFSET
    try:
        moment = datetime.combine(on or datetime.utcnow().date(), time(12, 0))
        return ZoneInfo(name).utcoffset(moment) or timedelta(0)
    except Exception:  # unknown timezone name, or no tz database on this machine
        return _DHAKA_OFFSET


def local_today(tz_name: Optional[str] = None) -> date:
    return (datetime.utcnow() + utc_offset(tz_name)).date()


def utc_bounds(start: date, end: date, offset: timedelta) -> Tuple[datetime, datetime]:
    """Half-open [from, to) UTC range covering the local days start..end."""
    return (
        datetime.combine(start, time.min) - offset,
        datetime.combine(end + timedelta(days=1), time.min) - offset,
    )


def local_day(column, offset: timedelta, dialect: str):
    """SQL expression: the local calendar day of a UTC timestamp column."""
    if dialect == "sqlite":
        return func.date(column, f"{int(offset.total_seconds() // 60):+d} minutes")
    return func.date(column + offset)


def as_date(value) -> date:
    """SQLite returns DATE() as text, PostgreSQL as a date."""
    return value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
