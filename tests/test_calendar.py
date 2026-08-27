from __future__ import annotations

from datetime import date

import pytest

from wtr.core.calendar import (
    RegularDays, holiday_dates, ignored_reason, monday_of, prior_windows, regular_days,
    week_label, week_window,
)
from wtr.core.model import CalendarEntry, Settings

S = Settings()
JAN26 = date(2026, 1, 26)      # Monday
FEB2 = date(2026, 2, 2)        # Monday


def hol(day: date, location: str = "Offshore", name: str = "H") -> CalendarEntry:
    return CalendarEntry(name, "Holiday", day, location)


def workday(day: date, location: str = "Offshore") -> CalendarEntry:
    return CalendarEntry("Saturday overtime", "Working Day", day, location)


def test_week_window_is_monday_to_saturday():
    w = week_window(JAN26)
    assert len(w) == 6
    assert w[0] == JAN26 and w[-1] == date(2026, 1, 31)
    assert [d.weekday() for d in w] == [0, 1, 2, 3, 4, 5]   # no Sunday


def test_week_window_rejects_a_non_monday():
    with pytest.raises(ValueError, match="Monday"):
        week_window(date(2026, 1, 27))


def test_monday_of_snaps_any_day_back_to_its_monday():
    assert monday_of(date(2026, 1, 31)) == JAN26      # Saturday
    assert monday_of(JAN26) == JAN26                  # already Monday
    assert monday_of(date(2026, 2, 1)) == JAN26       # Sunday belongs to the week before


def test_prior_windows_walks_backwards_most_recent_first():
    got = prior_windows(JAN26, count=3)
    assert [w[0] for w in got] == [date(2026, 1, 19), date(2026, 1, 12), date(2026, 1, 5)]
    assert all(len(w) == 6 for w in got)


def test_week_label_matches_the_historical_header_format():
    assert week_label(week_window(JAN26)) == "01-26 to 01-31"


def test_regular_days_is_the_baseline_when_no_holiday_falls_in_the_week():
    got = regular_days(week_window(JAN26), [hol(FEB2)], S)
    assert got == RegularDays(4.86, [], [])


def test_regular_days_subtracts_a_holiday_inside_the_week():
    """Feb 2-7 2026 contains Kashmir Day on Thursday the 5th, Offshore.
    The published Feb 1-6 sheet shows 3.86 on all 50 rows."""
    entry = hol(date(2026, 2, 5), "Offshore", "Kashmir Day")
    got = regular_days(week_window(FEB2), [entry], S)
    assert got.value == pytest.approx(3.86)
    assert got.holidays == [entry]


def test_regular_days_counts_each_holiday_date_once():
    """Two entries on one date (e.g. an Offshore and a Karachi row) must not
    subtract two days."""
    same_day = [hol(date(2026, 2, 5), "Offshore"), hol(date(2026, 2, 5), "Karachi")]
    assert regular_days(week_window(FEB2), same_day, S).value == pytest.approx(3.86)


def test_regular_days_subtracts_multiple_distinct_holidays():
    entries = [hol(date(2026, 2, 3)), hol(date(2026, 2, 5))]
    assert regular_days(week_window(FEB2), entries, S).value == pytest.approx(2.86)


def test_regular_days_ignores_locations_outside_the_configured_set():
    """Onshore is not ours. This is what protects us from the junk record
    'jhkhjkhjk4' sitting on an Onshore Thursday in December 2025."""
    assert regular_days(week_window(FEB2), [hol(date(2026, 2, 5), "Onshore")], S).value \
        == pytest.approx(4.86)


def test_regular_days_honours_karachi_because_it_is_in_the_default_set():
    assert regular_days(week_window(FEB2), [hol(date(2026, 2, 5), "Karachi")], S).value \
        == pytest.approx(3.86)


def test_working_day_adds_a_day():
    got = regular_days(week_window(JAN26), [workday(date(2026, 1, 31))], S)
    assert got.value == pytest.approx(5.86)
    assert len(got.working_days) == 1


def test_a_working_day_offsets_a_holiday_in_the_same_week():
    entries = [hol(date(2026, 1, 28)), workday(date(2026, 1, 31))]
    assert regular_days(week_window(JAN26), entries, S).value == pytest.approx(4.86)


def test_ignored_captures_a_location_that_does_not_exactly_match_and_leaves_value_unchanged():
    """A wrongly-cased or unlisted location must not silently keep Regular Days
    at baseline with no trace — it must land in `ignored`."""
    entry = hol(date(2026, 2, 5), "OFFSHORE")     # wrong case; exact match required
    got = regular_days(week_window(FEB2), [entry], S)
    assert got.value == pytest.approx(4.86)        # baseline unchanged — never matched
    assert got.ignored == [entry]


def test_ignored_captures_an_unrecognised_entry_type():
    entry = CalendarEntry("Public Holiday", "Public Holiday", date(2026, 2, 5), "Offshore")
    got = regular_days(week_window(FEB2), [entry], S)
    assert got.value == pytest.approx(4.86)
    assert got.ignored == [entry]


def test_ignored_entries_outside_the_window_are_not_reported():
    entry = CalendarEntry("Other week", "Public Holiday", date(2026, 3, 20), "Offshore")
    got = regular_days(week_window(FEB2), [entry], S)
    assert got.ignored == []


def test_ignored_reason_distinguishes_location_from_entry_type_mismatches():
    location_miss = hol(date(2026, 2, 5), "Karachi Office")
    type_miss = CalendarEntry("X", "Public Holiday", date(2026, 2, 5), "Offshore")
    assert "location" in ignored_reason(location_miss, S)
    assert "entry_type" in ignored_reason(type_miss, S)


def test_matching_entries_do_not_also_appear_in_ignored():
    entry = hol(date(2026, 2, 5), "Offshore")
    got = regular_days(week_window(FEB2), [entry], S)
    assert got.ignored == []


def test_holiday_dates_returns_only_applicable_in_window_holidays():
    entries = [
        hol(date(2026, 2, 5), "Offshore"),
        hol(date(2026, 2, 5), "Karachi"),        # duplicate date
        hol(date(2026, 2, 4), "Onshore"),        # wrong location
        hol(date(2026, 3, 20), "Offshore"),      # outside the window
        workday(date(2026, 2, 6)),               # not a Holiday
    ]
    assert holiday_dates(week_window(FEB2), entries, S) == {date(2026, 2, 5)}


def test_a_working_day_outside_the_configured_locations_is_ignored():
    """The location filter applies to Working Day exactly as it does to Holiday.

    Noted as a test gap and worth closing: a Working Day ADDS to the baseline, so a
    filter that leaked here would credit everybody with a day another location
    worked -- the same failure as Simcoe Day, in the opposite direction.
    """
    settings = Settings(holiday_locations=frozenset({"Karachi"}))
    window = week_window(JAN26)
    result = regular_days(window, [workday(date(2026, 1, 31), "Onshore")], settings)

    assert result.value == pytest.approx(settings.regular_days_baseline)
    assert result.working_days == []


def test_two_working_day_entries_on_one_date_count_once():
    """One date is one day, however many locations or duplicates name it.

    Counting per ENTRY would credit a Saturday twice when two locations both
    recorded it, quietly raising everyone's baseline for that week.
    """
    settings = Settings(holiday_locations=frozenset({"Karachi", "Offshore"}))
    window = week_window(JAN26)
    saturday = date(2026, 1, 31)

    twice = regular_days(
        window, [workday(saturday, "Karachi"), workday(saturday, "Offshore")],
        settings)
    once = regular_days(window, [workday(saturday, "Karachi")], settings)
    assert twice.value == pytest.approx(once.value)
