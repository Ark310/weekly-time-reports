"""Week windows and Regular Days. Pure stdlib.

The report week is Monday to Saturday, six columns, always. Sunday is never a column;
`monday_of` therefore treats a Sunday as belonging to the week that just ended.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from wtr.core.model import CalendarEntry, Settings

WEEK_LENGTH = 6              # Mon..Sat
HOLIDAY = "Holiday"
WORKING_DAY = "Working Day"


def monday_of(day: date) -> date:
    """Snap any date back to the Monday of its report week."""
    return day - timedelta(days=day.weekday())


def week_window(monday: date) -> list[date]:
    if monday.weekday() != 0:
        raise ValueError(f"{monday} is not a Monday; use monday_of() first")
    return [monday + timedelta(days=i) for i in range(WEEK_LENGTH)]


def prior_windows(monday: date, count: int = 3) -> list[list[date]]:
    """The `count` windows immediately before `monday`, most recent first."""
    return [week_window(monday - timedelta(weeks=n)) for n in range(1, count + 1)]


def week_label(window: Sequence[date]) -> str:
    """'01-26 to 01-31', matching the historical O/P/Q column headers."""
    return f"{window[0]:%m-%d} to {window[-1]:%m-%d}"


@dataclass(frozen=True)
class RegularDays:
    value: float
    holidays: list[CalendarEntry]
    working_days: list[CalendarEntry]


def _applicable(
    entries: Iterable[CalendarEntry], window: Sequence[date], settings: Settings,
    entry_type: str,
) -> list[CalendarEntry]:
    in_window = set(window)
    return [e for e in entries
            if e.entry_type == entry_type
            and e.day in in_window
            and e.location in settings.holiday_locations]


def regular_days(
    window: Sequence[date], entries: Iterable[CalendarEntry], settings: Settings,
) -> RegularDays:
    """baseline - holidays + working days, counting each DATE once.

    Counting distinct dates matters: a single day can carry both an Offshore and a
    Karachi record, and that is one day off, not two.
    """
    entries = list(entries)
    holidays = _applicable(entries, window, settings, HOLIDAY)
    working = _applicable(entries, window, settings, WORKING_DAY)
    value = (settings.regular_days_baseline
             - len({e.day for e in holidays})
             + len({e.day for e in working}))
    return RegularDays(value=value, holidays=holidays, working_days=working)


def holiday_dates(
    window: Sequence[date], entries: Iterable[CalendarEntry], settings: Settings,
) -> set[date]:
    """Dates already removed from Regular Days by a holiday.

    `absence` skips leave on these dates: the day is gone from Regular Days once
    already, and counting it again would subtract it twice from Days Reported.
    """
    return {e.day for e in _applicable(entries, window, settings, HOLIDAY)}
