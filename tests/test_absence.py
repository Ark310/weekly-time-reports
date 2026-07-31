from __future__ import annotations

from datetime import date

import pytest

from wtr.core.absence import absence_by_user, absent_days
from wtr.core.calendar import week_window
from wtr.core.model import LeaveRecord, RosterEntry, Settings
from wtr.core.normalize import build_alias_map

S = Settings()
JAN26 = date(2026, 1, 26)
WINDOW = week_window(JAN26)
ROSTER = [
    RosterEntry("A.Patel", "Duarte Patel", "CSQA", aliases=("Duarte.Patel",)),
    RosterEntry("slena", "Tessa Lena", "SQA"),
    RosterEntry("quinlan", "Quinlan Ashby", "CSQA"),
    RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
]
AMAP = build_alias_map(ROSTER)


def run(leaves, holidays=frozenset(), window=WINDOW):
    return absence_by_user(leaves, window, set(holidays), AMAP, S)


def test_leave_and_sick_are_full_days_half_day_is_half():
    got, devs = run([
        LeaveRecord("oakes", "Leave", date(2026, 1, 26), date(2026, 1, 26)),
        LeaveRecord("quinlan", "Sick", date(2026, 1, 27), date(2026, 1, 27)),
        LeaveRecord("slena", "Half Day", date(2026, 1, 28), date(2026, 1, 28)),
    ])
    assert devs == []
    assert got["oakes"][date(2026, 1, 26)].weight == 1.0
    assert got["oakes"][date(2026, 1, 26)].label == "ON LEAVE"
    assert got["quinlan"][date(2026, 1, 27)].label == "SICK"
    assert got["slena"][date(2026, 1, 28)].weight == 0.5
    assert got["slena"][date(2026, 1, 28)].label == "HALF DAY"


def test_leave_type_matching_is_case_insensitive():
    got, devs = run([LeaveRecord("oakes", "half day", date(2026, 1, 26), date(2026, 1, 26))])
    assert devs == []
    assert got["oakes"][date(2026, 1, 26)].weight == 0.5


def test_a_multi_day_range_expands_to_each_date_and_clips_to_the_window():
    """quinlan 7/27 -> 8/7 in the real data; here a range that starts before the window."""
    got, _ = run([LeaveRecord("quinlan", "Leave", date(2026, 1, 22), date(2026, 1, 28))])
    assert sorted(got["quinlan"]) == [JAN26, date(2026, 1, 27), date(2026, 1, 28)]
    assert absent_days(got["quinlan"]) == pytest.approx(3.0)


def test_saturday_counts_and_sunday_never_does():
    """A Mon-Sun range: Saturday the 31st counts, Sunday Feb 1 is outside the window
    anyway, so use a range that straddles the interior Sunday of the prior week."""
    got, _ = run([LeaveRecord("slena", "Leave", JAN26, date(2026, 2, 1))])
    assert date(2026, 1, 31) in got["slena"]          # Saturday counts
    assert date(2026, 2, 1) not in got["slena"]       # Sunday never
    assert absent_days(got["slena"]) == pytest.approx(6.0)


def test_sunday_inside_a_range_is_skipped_not_merely_out_of_window():
    """Window Jan 19-24; the range covers Sunday Jan 25 too. Only Mon-Sat count."""
    window = week_window(date(2026, 1, 19))
    got, _ = absence_by_user(
        [LeaveRecord("quinlan", "Leave", date(2026, 1, 19), date(2026, 1, 25))],
        window, set(), AMAP, S)
    assert len(got["quinlan"]) == 6
    assert all(d.weekday() != 6 for d in got["quinlan"])


def test_leave_landing_on_a_holiday_is_skipped():
    """The holiday already left Regular Days; counting it again would subtract the
    same day from Days Reported twice."""
    got, _ = run(
        [LeaveRecord("oakes", "Leave", date(2026, 1, 27), date(2026, 1, 28))],
        holidays={date(2026, 1, 27)},
    )
    assert sorted(got["oakes"]) == [date(2026, 1, 28)]
    assert absent_days(got["oakes"]) == pytest.approx(1.0)


def test_the_largest_weight_wins_when_records_overlap_on_one_date():
    got, _ = run([
        LeaveRecord("oakes", "Half Day", JAN26, JAN26),
        LeaveRecord("oakes", "Leave", JAN26, JAN26),
    ])
    assert got["oakes"][JAN26].weight == 1.0
    assert got["oakes"][JAN26].label == "ON LEAVE"


def test_three_half_days_sum_to_one_point_five():
    """moretti's hand-typed J=1.5 on the Jan 25-31 sheet was three half days."""
    got, _ = run([
        LeaveRecord("oakes", "Half Day", JAN26, JAN26),
        LeaveRecord("oakes", "Half Day", date(2026, 1, 27), date(2026, 1, 27)),
        LeaveRecord("oakes", "Half Day", date(2026, 1, 28), date(2026, 1, 28)),
    ])
    assert absent_days(got["oakes"]) == pytest.approx(1.5)


def test_records_entirely_outside_the_window_are_ignored():
    got, devs = run([LeaveRecord("oakes", "Leave", date(2026, 3, 2), date(2026, 3, 6))])
    assert got == {} and devs == []


def test_an_alias_resolves_to_the_canonical_username():
    got, devs = run([LeaveRecord("Duarte.Patel", "Leave", JAN26, JAN26)])
    assert devs == []
    assert "A.Patel" in got and "Duarte.Patel" not in got


def test_an_unknown_user_is_flagged_not_dropped_silently():
    got, devs = run([LeaveRecord("nolan", "Leave", JAN26, JAN26)])
    assert got == {}
    assert [d.kind for d in devs] == ["unknown_leave_user"]
    assert "nolan" in devs[0].subject


def test_an_unrecognised_leave_type_counts_as_a_full_day_and_is_flagged():
    got, devs = run([LeaveRecord("oakes", "Bereavement", JAN26, JAN26)])
    assert got["oakes"][JAN26].weight == 1.0
    assert [d.kind for d in devs] == ["unknown_leave_type"]


def test_a_reversed_range_is_flagged_and_skipped():
    got, devs = run([LeaveRecord("oakes", "Leave", date(2026, 1, 28), JAN26)])
    assert got == {}
    assert [d.kind for d in devs] == ["bad_leave_range"]


def test_absent_days_of_nothing_is_zero():
    assert absent_days({}) == 0.0
