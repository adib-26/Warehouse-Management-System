"""Calendar features that are known in advance for any forecast date.

The holiday list is rule-based, so it covers M5 (2011-2016) and current WMS
dates alike. SNAP days follow the fixed monthly schedule in the M5 calendar
for California, Texas, and Wisconsin.
"""

from datetime import date, timedelta

import numpy as np


# Integer codes start at 1. Code 0 means the date is not a listed holiday.
HOLIDAY_NAMES = (
    "New Year's Day",
    "Martin Luther King Jr. Day",
    "Super Bowl",
    "Valentine's Day",
    "Presidents' Day",
    "St. Patrick's Day",
    "Easter",
    "Cinco de Mayo",
    "Mother's Day",
    "Memorial Day",
    "Father's Day",
    "Independence Day",
    "Labor Day",
    "Columbus Day",
    "Halloween",
    "Veterans Day",
    "Thanksgiving",
    "Black Friday",
    "Christmas Eve",
    "Christmas Day",
    "New Year's Eve",
)
HOLIDAY_CODES = {name: code for code, name in enumerate(HOLIDAY_NAMES, start=1)}

# Days between a date and the nearest listed holiday are capped here. Beyond
# a few weeks the distance carries no extra signal.
HOLIDAY_DISTANCE_CAP = 60

SNAP_DAYS = {
    "CA": frozenset(range(1, 11)),
    "TX": frozenset({1, 3, 5, 6, 7, 9, 11, 12, 13, 15}),
    "WI": frozenset({2, 3, 5, 6, 8, 9, 11, 12, 14, 15}),
}

MONDAY, THURSDAY, SUNDAY = 0, 3, 6


def _nth_weekday(year: int, month: int, weekday: int, occurrence: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (occurrence - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    following_month = date(year + month // 12, month % 12 + 1, 1)
    last = following_month - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def easter_sunday(year: int) -> date:
    """Western Easter by the anonymous Gregorian computus."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741 - the algorithm's name
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def us_retail_holidays(year: int) -> dict[date, str]:
    """US federal holidays plus the retail events in the M5 calendar."""
    thanksgiving = _nth_weekday(year, 11, THURSDAY, 4)
    # The Super Bowl moved from the first to the second Sunday of February
    # when the NFL regular season grew to 17 games in 2021.
    super_bowl = _nth_weekday(year, 2, SUNDAY, 2 if year >= 2022 else 1)
    holidays = {
        date(year, 1, 1): "New Year's Day",
        _nth_weekday(year, 1, MONDAY, 3): "Martin Luther King Jr. Day",
        super_bowl: "Super Bowl",
        date(year, 2, 14): "Valentine's Day",
        _nth_weekday(year, 2, MONDAY, 3): "Presidents' Day",
        date(year, 3, 17): "St. Patrick's Day",
        easter_sunday(year): "Easter",
        date(year, 5, 5): "Cinco de Mayo",
        _nth_weekday(year, 5, SUNDAY, 2): "Mother's Day",
        _last_weekday(year, 5, MONDAY): "Memorial Day",
        _nth_weekday(year, 6, SUNDAY, 3): "Father's Day",
        date(year, 7, 4): "Independence Day",
        _nth_weekday(year, 9, MONDAY, 1): "Labor Day",
        _nth_weekday(year, 10, MONDAY, 2): "Columbus Day",
        date(year, 10, 31): "Halloween",
        date(year, 11, 11): "Veterans Day",
        thanksgiving: "Thanksgiving",
        thanksgiving + timedelta(days=1): "Black Friday",
        date(year, 12, 24): "Christmas Eve",
        date(year, 12, 25): "Christmas Day",
        date(year, 12, 31): "New Year's Eve",
    }
    return holidays


def calendar_table(start: date, days: int) -> dict[str, np.ndarray]:
    """Return per-day calendar arrays for ``days`` consecutive dates from ``start``."""
    if days < 0:
        raise ValueError("days must be non-negative")
    dates = [start + timedelta(days=offset) for offset in range(days)]
    holidays: dict[date, str] = {}
    first_year = start.year - 1
    last_year = (dates[-1].year if dates else start.year) + 1
    for year in range(first_year, last_year + 1):
        holidays.update(us_retail_holidays(year))
    holiday_dates = sorted(holidays)
    ordinals = np.array([value.toordinal() for value in holiday_dates], dtype=np.int64)
    day_ordinals = np.array([value.toordinal() for value in dates], dtype=np.int64)

    # Distance to the next holiday on or after each date, and to the latest
    # holiday on or before it.
    next_index = np.searchsorted(ordinals, day_ordinals, side="left")
    previous_index = np.searchsorted(ordinals, day_ordinals, side="right") - 1
    days_to = ordinals[np.clip(next_index, 0, len(ordinals) - 1)] - day_ordinals
    days_after = day_ordinals - ordinals[np.clip(previous_index, 0, len(ordinals) - 1)]

    return {
        "dow": np.array([value.weekday() for value in dates], dtype=np.float32),
        "day_of_month": np.array([value.day for value in dates], dtype=np.float32),
        "month": np.array([value.month for value in dates], dtype=np.float32),
        "day_of_year": np.array(
            [value.timetuple().tm_yday for value in dates], dtype=np.float32
        ),
        "holiday": np.array(
            [HOLIDAY_CODES.get(holidays.get(value, ""), 0) for value in dates],
            dtype=np.float32,
        ),
        "days_to_holiday": np.clip(days_to, 0, HOLIDAY_DISTANCE_CAP).astype(np.float32),
        "days_after_holiday": np.clip(days_after, 0, HOLIDAY_DISTANCE_CAP).astype(
            np.float32
        ),
    }


def snap_flags(region: str | None, start: date, days: int) -> np.ndarray | None:
    """SNAP benefit days for an M5 state, or ``None`` when the region has no schedule."""
    schedule = SNAP_DAYS.get((region or "").upper())
    if schedule is None:
        return None
    return np.array(
        [(start + timedelta(days=offset)).day in schedule for offset in range(days)],
        dtype=np.float32,
    )
