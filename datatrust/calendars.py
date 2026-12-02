"""Business calendars used for calendar-aware freshness checks."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

BERLIN = ZoneInfo("Europe/Berlin")
NEW_YORK = ZoneInfo("America/New_York")


def easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def target_closing_days(year: int) -> set[date]:
    """TARGET2 closing days: New Year, Good Friday, Easter Monday, 1 May, 25 and 26 Dec."""
    e = easter(year)
    return {
        date(year, 1, 1),
        e - timedelta(days=2),
        e + timedelta(days=1),
        date(year, 5, 1),
        date(year, 12, 25),
        date(year, 12, 26),
    }


def is_target_day(d: date) -> bool:
    return d.weekday() < 5 and d not in target_closing_days(d.year)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    d = date(year, month + 1, 1) - timedelta(days=1) if month < 12 else date(year, 12, 31)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def us_federal_holidays(year: int) -> set[date]:
    fixed = [date(year, 1, 1), date(year, 6, 19), date(year, 7, 4), date(year, 11, 11), date(year, 12, 25)]
    observed = set()
    for h in fixed:
        if h.weekday() == 5:
            observed.add(h - timedelta(days=1))
        elif h.weekday() == 6:
            observed.add(h + timedelta(days=1))
        else:
            observed.add(h)
    observed |= {
        _nth_weekday(year, 1, 0, 3),   # MLK
        _nth_weekday(year, 2, 0, 3),   # Presidents
        _last_weekday(year, 5, 0),     # Memorial
        _nth_weekday(year, 9, 0, 1),   # Labor
        _nth_weekday(year, 10, 0, 2),  # Columbus
        _nth_weekday(year, 11, 3, 4),  # Thanksgiving
    }
    return observed


def is_us_business_day(d: date) -> bool:
    if d.weekday() >= 5:
        return False
    return d not in us_federal_holidays(d.year) and d not in us_federal_holidays(d.year + 1)


def prev_day(d: date, pred) -> date:
    d -= timedelta(days=1)
    while not pred(d):
        d -= timedelta(days=1)
    return d


def last_expected_ecb_date(now: datetime) -> date:
    """Most recent date for which ECB rates should already be published (cutoff 20:00 Berlin: published about 16:00, plus slack for hourly polling)."""
    local = now.astimezone(BERLIN)
    today = local.date()
    if is_target_day(today) and local.hour >= 20:
        return today
    return prev_day(today, is_target_day)


def ecb_expected_dates(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if is_target_day(d):
            out.append(d)
        d += timedelta(days=1)
    return out


def last_expected_treasury_date(now: datetime) -> date:
    """Debt to the Penny: expect at least the previous US business day."""
    today = now.astimezone(NEW_YORK).date()
    return prev_day(today, is_us_business_day)


def business_days_between(a: date, b: date, pred) -> int:
    """Count business days in (a, b]."""
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if pred(d):
            n += 1
    return n
