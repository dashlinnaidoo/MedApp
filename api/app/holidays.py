"""South African public holidays (Public Holidays Act 36 of 1994).

When one falls on a Sunday, the Monday after is a holiday too. One-off days,
such as an election day, are added by the practice as a closed day.
"""

from datetime import date, timedelta
from functools import lru_cache

FIXED = (
    (1, 1, "New Year's Day"),
    (3, 21, "Human Rights Day"),
    (4, 27, "Freedom Day"),
    (5, 1, "Workers' Day"),
    (6, 16, "Youth Day"),
    (8, 9, "National Women's Day"),
    (9, 24, "Heritage Day"),
    (12, 16, "Day of Reconciliation"),
    (12, 25, "Christmas Day"),
    (12, 26, "Day of Goodwill"),
)


def easter_sunday(year: int) -> date:
    """Gregorian Easter (the anonymous, or Meeus/Jones/Butcher, method)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


@lru_cache(maxsize=32)
def public_holidays(year: int) -> dict[date, str]:
    easter = easter_sunday(year)
    days = {date(year, m, d): name for m, d, name in FIXED}
    days[easter - timedelta(days=2)] = "Good Friday"
    days[easter + timedelta(days=1)] = "Family Day"
    for day, name in list(days.items()):
        if day.weekday() == 6:
            days.setdefault(day + timedelta(days=1), f"{name} (observed)")
    return dict(sorted(days.items()))


def holiday_name(day: date) -> str | None:
    return public_holidays(day.year).get(day)
