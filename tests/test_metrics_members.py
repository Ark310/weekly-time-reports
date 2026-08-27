from __future__ import annotations

from datetime import date

import pytest

from wtr.core.calendar import week_window
from wtr.core.model import Absence, LedgerRow, RosterEntry, Settings
from wtr.core.metrics import hours_grid, member_row, sunday_hours
from wtr.core.normalize import build_alias_map

S = Settings()
JAN26 = date(2026, 1, 26)
WINDOW = week_window(JAN26)
ROSTER = [
    RosterEntry("A.Patel", "Duarte Patel", "CSQA", aliases=("Duarte.Patel",)),
    RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
    RosterEntry("slena", "Tessa Lena", "SQA"),
]
AMAP = build_alias_map(ROSTER)


def test_hours_grid_sums_multiple_entries_per_person_per_day():
    rows = [
        LedgerRow("oakes", JAN26, 4.0),
        LedgerRow("oakes", JAN26, 3.02),
        LedgerRow("oakes", date(2026, 1, 27), 6.58),
    ]
    grid, devs = hours_grid(rows, WINDOW, AMAP)
    assert devs == []
    assert grid["oakes"][JAN26] == pytest.approx(7.02)
    assert grid["oakes"][date(2026, 1, 27)] == pytest.approx(6.58)


def test_hours_grid_drops_rows_outside_the_window_without_complaint():
    rows = [LedgerRow("oakes", date(2026, 1, 20), 8.0), LedgerRow("oakes", JAN26, 7.0)]
    grid, devs = hours_grid(rows, WINDOW, AMAP)
    assert grid["oakes"] == {JAN26: pytest.approx(7.0)}
    assert devs == []


def test_hours_grid_resolves_aliases_and_flags_unknown_users_once():
    rows = [
        LedgerRow("Duarte.Patel", JAN26, 7.0),
        LedgerRow("nolan", JAN26, 3.0),
        LedgerRow("nolan", date(2026, 1, 27), 4.0),
    ]
    grid, devs = hours_grid(rows, WINDOW, AMAP)
    assert grid["A.Patel"][JAN26] == pytest.approx(7.0)
    assert "nolan" not in grid
    assert [d.kind for d in devs] == ["unknown_ledger_user"]
    assert "7.00" in devs[0].detail          # both rows' hours reported together


def test_sunday_hours_reports_what_the_mon_sat_window_excludes():
    rows = [
        LedgerRow("oakes", date(2026, 1, 25), 3.5),    # the Sunday before
        LedgerRow("oakes", JAN26, 7.0),
    ]
    assert sunday_hours(rows, JAN26, AMAP) == pytest.approx(3.5)


def test_member_row_computes_the_full_chain_with_no_absence():
    hours = {JAN26: 7.02, date(2026, 1, 27): 6.58, date(2026, 1, 28): 7.03,
             date(2026, 1, 29): 7.5, date(2026, 1, 30): 7.5}
    m = member_row("oakes", "Business Services", hours, {}, 4.86, S)
    assert m.grand_total == pytest.approx(35.63)
    assert m.regular_days == pytest.approx(4.86)
    assert m.absent_days == pytest.approx(0.0)
    assert m.days_reported == pytest.approx(4.86)
    assert m.average == pytest.approx(35.63 / 4.86)
    assert m.markers == {}
    assert m.is_reporting is True


def test_member_row_with_a_half_day_matches_the_published_sheet():
    """oakes, Jan 25-31: 35.63 hours, one Half Day -> J=0.5, K=4.36."""
    hours = {JAN26: 7.02, date(2026, 1, 27): 6.58, date(2026, 1, 28): 7.03,
             date(2026, 1, 29): 7.5, date(2026, 1, 30): 7.5}
    absences = {date(2026, 1, 31): Absence(0.5, "HALF DAY")}
    m = member_row("oakes", "Business Services", hours, absences, 4.86, S)
    assert m.absent_days == pytest.approx(0.5)
    assert m.days_reported == pytest.approx(4.36)
    assert m.average == pytest.approx(35.63 / 4.36)
    assert m.markers == {date(2026, 1, 31): "HALF DAY"}


def test_member_row_matches_duarte_patel_from_the_published_sheet():
    """7 + 6.75 + 2 + 0.5 = 16.25, one Leave and one Half Day -> J=1.5, K=3.36."""
    hours = {JAN26: 7.0, date(2026, 1, 27): 6.75, date(2026, 1, 28): 2.0,
             date(2026, 1, 30): 0.5}
    absences = {date(2026, 1, 29): Absence(1.0, "ON LEAVE"),
                date(2026, 1, 31): Absence(0.5, "HALF DAY")}
    m = member_row("A.Patel", "CSQA", hours, absences, 4.86, S)
    assert m.grand_total == pytest.approx(16.25)
    assert m.absent_days == pytest.approx(1.5)
    assert m.days_reported == pytest.approx(3.36)
    assert m.average == pytest.approx(16.25 / 3.36)


def test_a_half_day_still_counts_when_hours_were_logged_that_day():
    """The number is kept AND the absence counts — the legacy sheet could only do one."""
    hours = {JAN26: 4.0}
    absences = {JAN26: Absence(0.5, "HALF DAY")}
    m = member_row("oakes", "Business Services", hours, absences, 4.86, S)
    assert m.hours[JAN26] == pytest.approx(4.0)     # not overwritten
    assert m.markers[JAN26] == "HALF DAY"
    assert m.absent_days == pytest.approx(0.5)
    assert m.grand_total == pytest.approx(4.0)


def test_days_reported_is_floored_at_zero_and_average_becomes_none():
    """slena: five full-week Leaves. Legacy left K at -0.14 and typed M as N/A."""
    absences = {d: Absence(1.0, "ON LEAVE") for d in WINDOW[:5]}
    m = member_row("slena", "SQA", {}, absences, 4.86, S)
    assert m.absent_days == pytest.approx(5.0)
    assert m.days_reported == 0.0                  # not -0.14
    assert m.average is None
    assert m.is_reporting is False


def test_expected_hours_is_days_reported_times_standard_hours():
    m = member_row("oakes", "Business Services", {JAN26: 7.0}, {}, 4.86, S)
    assert m.days_reported * S.standard_hours == pytest.approx(34.02)


def test_a_member_with_no_hours_but_days_reported_averages_zero_not_none():
    m = member_row("oakes", "Business Services", {}, {}, 4.86, S)
    assert m.grand_total == 0.0
    assert m.average == pytest.approx(0.0)
    assert m.is_reporting is True


def test_one_unrostered_person_spelled_two_ways_is_one_deviation():
    """Resolution lowercases; the tally used to key on the raw spelling.

    "Nolan" and "nolan" are one person and produced two deviations, each showing
    only part of the hours at stake -- so the figure that decides whether it is
    worth chasing was wrong in both.
    """
    window = week_window(date(2026, 1, 26))
    rows = [LedgerRow("Nolan", window[0], 4.0),
            LedgerRow("nolan", window[1], 3.0),
            LedgerRow("  NOLAN  ", window[2], 2.0)]

    _grid, deviations = hours_grid(rows, window, {})

    assert len(deviations) == 1, [d.subject for d in deviations]
    assert "9.00 hours" in deviations[0].detail
    assert deviations[0].subject == "Nolan", "the first spelling seen is reported"
