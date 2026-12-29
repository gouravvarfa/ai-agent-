"""NSE market-time helpers (IST)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

IST = timezone(timedelta(hours=5, minutes=30))
OPEN = time(9, 15)
CLOSE = time(15, 30)


def now_ist() -> datetime:
    return datetime.now(IST)


def load_holidays(path: Path) -> set[date]:
    """One YYYY-MM-DD per line; '#' starts a comment."""
    if not path.exists():
        return set()
    days = set()
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            days.add(date.fromisoformat(line))
    return days


def is_trading_day(day: date, holidays: set[date]) -> bool:
    return day.weekday() < 5 and day not in holidays


def is_market_open(moment: datetime, holidays: set[date]) -> bool:
    local = moment.astimezone(IST)
    return is_trading_day(local.date(), holidays) and OPEN <= local.time() <= CLOSE


def last_trading_day(on_or_before: date, holidays: set[date]) -> date:
    day = on_or_before
    while not is_trading_day(day, holidays):
        day -= timedelta(days=1)
    return day
