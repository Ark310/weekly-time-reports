"""LateIn/EarlyOut: weight 0, counted per day, and it never excuses the day."""
from __future__ import annotations

from datetime import date

import pytest

from wtr.core.absence import (
    LEAVE_WEIGHTS, LATE, absence_by_user, absent_days, late_instances,
    leave_weight, leave_weight_table,
)
from wtr.core.assemble import build_report
from wtr.core.calendar import week_window
from wtr.core.model import LeaveRecord, LedgerRow, RosterEntry, Settings

S = Settings()
MONDAY = date(2026, 8, 17)
WINDOW = week_window(MONDAY)
ALIASES = {"tremont": "tremont", "xavier": "xavier", "quinlan": "quinlan"}


def leave(user, kind, day, to=None):
    return LeaveRecord(user, kind, day, to or day)


# --- the weight table -------------------------------------------------------

@pytest.mark.parametrize("leave_type,expected", [
    ("Leave", 1.0),
    ("Absent", 1.0),
    ("Sick", 1.0),
    ("Half Day", 0.5),
    ("LateIn/EarlyOut", 0.0),
])
def test_each_leave_type_deducts_what_the_operator_specified(leave_type, expected):
    assert leave_weight(leave_type, S) == expected


def test_the_weight_lookup_ignores_case_and_padding():
    """The portal's Type column is free text and has arrived padded before."""
    assert leave_weight("  LATEIN/EARLYOUT  ", S) == 0.0
    assert leave_weight("half day", S) == 0.5


def test_an_unknown_type_still_costs_a_full_day():
    """The safe default. A type nobody has told the engine about must not silently
    weigh nothing -- it also raises a deviation, which is how LateIn was caught."""
    assert leave_weight("Sabbatical", S) == 1.0


def test_the_half_day_weight_follows_the_setting_and_the_others_do_not():
    lenient = Settings(half_day_weight=0.25)
    assert leave_weight("Half Day", lenient) == 0.25
    assert leave_weight("Leave", lenient) == 1.0
    assert leave_weight("LateIn/EarlyOut", lenient) == 0.0


def test_the_rules_table_shows_late_at_zero():
    rows = {portal_type: weight for portal_type, _m, weight, _n in leave_weight_table(S)}
    assert rows["LateIn/EarlyOut"] == 0.0
    assert rows["Leave"] == 1.0 and rows["Sick"] == 1.0 and rows["Absent"] == 1.0
    assert rows["Half Day"] == 0.5


# --- what it does to a member ----------------------------------------------

def test_a_late_deducts_nothing_from_approved_absent_days():
    """The whole point. A late does not excuse the day, so Expected Work Days --
    and therefore Expected Hours -- must not move."""
    absences, _dev = absence_by_user(
        [leave("quinlan", "LateIn/EarlyOut", date(2026, 8, 19))],
        WINDOW, set(), ALIASES, S)
    assert absent_days(absences["quinlan"]) == 0.0


def test_a_late_still_marks_the_day_so_it_is_visible():
    """Weight 0, but the operator asked to see WHICH day it was."""
    absences, _dev = absence_by_user(
        [leave("quinlan", "LateIn/EarlyOut", date(2026, 8, 19))],
        WINDOW, set(), ALIASES, S)
    assert absences["quinlan"][date(2026, 8, 19)].label == "LATE IN / EARLY OUT"


def test_a_late_raises_no_unknown_type_deviation():
    """It used to. That deviation was the only warning the numbers were wrong."""
    _abs, deviations = absence_by_user(
        [leave("quinlan", "LateIn/EarlyOut", date(2026, 8, 19))],
        WINDOW, set(), ALIASES, S)
    assert [d.kind for d in deviations] == []


def test_a_half_day_and_a_late_on_one_day_still_deducts_the_half_day():
    """The operator's ruling: subtract 0.5 for the half day AND count the late.

    The day-level rule keeps the LARGEST weight, so 0.5 beats the late's 0 --
    which is why the count has to be tracked separately from the absence.
    """
    records = [leave("xavier", "Half Day", date(2026, 8, 19)),
               leave("xavier", "LateIn/EarlyOut", date(2026, 8, 19))]
    absences, _dev = absence_by_user(records, WINDOW, set(), ALIASES, S)
    assert absent_days(absences["xavier"]) == 0.5
    assert late_instances(records, WINDOW, ALIASES) == {"xavier": 1}


def test_the_order_of_the_records_does_not_change_the_deduction():
    """Largest-weight-wins must not depend on which row the portal returned first.

    BOTH orders are asserted on purpose. Checking one only would pass equally
    against a "last record wins" rule, which gives 0.5 when the half day happens to
    come second and 0.0 when it does not -- a deduction that depends on the order
    the portal's table was paged in.
    """
    half = leave("xavier", "Half Day", date(2026, 8, 19))
    late = leave("xavier", "LateIn/EarlyOut", date(2026, 8, 19))
    for order in ([half, late], [late, half]):
        absences, _d = absence_by_user(order, WINDOW, set(), ALIASES, S)
        assert absent_days(absences["xavier"]) == 0.5, \
            f"order {[r.leave_type for r in order]} gave the wrong deduction"
        assert absences["xavier"][date(2026, 8, 19)].label == "HALF DAY"


# --- counting ---------------------------------------------------------------

def test_two_late_records_on_one_day_count_once():
    """tremont really has two, IDs 940 and 993 on 2026-08-24. One late day, not two."""
    records = [leave("tremont", "LateIn/EarlyOut", date(2026, 8, 21)),
               leave("tremont", "LateIn/EarlyOut", date(2026, 8, 21))]
    assert late_instances(records, WINDOW, ALIASES) == {"tremont": 1}


def test_lates_on_different_days_count_separately():
    records = [leave("tremont", "LateIn/EarlyOut", date(2026, 8, 18)),
               leave("tremont", "LateIn/EarlyOut", date(2026, 8, 21))]
    assert late_instances(records, WINDOW, ALIASES) == {"tremont": 2}


def test_a_late_outside_the_window_is_not_counted():
    """Every record on the portal is read; only this week's belong on this sheet."""
    records = [leave("tremont", "LateIn/EarlyOut", date(2026, 8, 24))]
    assert late_instances(records, WINDOW, ALIASES) == {}


def test_a_multi_day_late_counts_each_weekday_it_covers():
    records = [leave("tremont", "LateIn/EarlyOut", date(2026, 8, 17), date(2026, 8, 19))]
    assert late_instances(records, WINDOW, ALIASES) == {"tremont": 3}


def test_a_late_on_a_sunday_is_not_counted():
    """The report is Mon-Sat, so a Sunday late belongs to no week on the sheet.

    Asserts the guarantee at its real source -- the window itself contains no
    Sunday -- rather than pretending a weekday check inside the loop does the
    work. It did not: iterating the window can never yield a Sunday, and the
    first version of this test passed against a mutation that deleted that
    check outright. The check has since been removed as dead code.
    """
    sunday = date(2026, 8, 23)
    assert sunday.weekday() == 6
    assert sunday not in WINDOW, "the window must not contain a Sunday"
    assert all(day.weekday() != 6 for day in WINDOW)
    assert late_instances([leave("tremont", "LateIn/EarlyOut", sunday)],
                          WINDOW, ALIASES) == {}

    # A record spanning the weekend counts only the days that are on the sheet.
    spanning = leave("tremont", "LateIn/EarlyOut",
                     date(2026, 8, 21), date(2026, 8, 24))
    assert late_instances([spanning], WINDOW, ALIASES) == {"tremont": 2}


def test_a_late_for_someone_off_the_roster_is_not_counted():
    assert late_instances([leave("stranger", "LateIn/EarlyOut", date(2026, 8, 19))],
                          WINDOW, ALIASES) == {}


def test_other_leave_types_are_not_counted_as_lates():
    records = [leave("quinlan", "Half Day", date(2026, 8, 18)),
               leave("quinlan", "Leave", date(2026, 8, 19)),
               leave("quinlan", "Sick", date(2026, 8, 20))]
    assert late_instances(records, WINDOW, ALIASES) == {}


# --- end to end -------------------------------------------------------------

def test_a_late_lowers_the_average_instead_of_raising_it():
    """Measured on real data and the reason this was urgent.

    Before the fix a late shrank the divisor, so somebody late read BETTER than
    somebody punctual. Here the hours are held constant and only the leave type
    changes: the late must leave the expectation alone and the average low.
    """
    roster = [RosterEntry("quinlan", "Quinlan", "CSQA")]
    hours = [LedgerRow("quinlan", day, 6.0) for day in WINDOW[:5]]

    as_late = build_report(
        ledger_rows=hours, leaves=[leave("quinlan", "LateIn/EarlyOut", WINDOW[2])],
        calendar_entries=[], roster=roster, monday=MONDAY, settings=S)
    as_half = build_report(
        ledger_rows=hours, leaves=[leave("quinlan", "Half Day", WINDOW[2])],
        calendar_entries=[], roster=roster, monday=MONDAY, settings=S)

    late_member = as_late.members[0]
    half_member = as_half.members[0]

    assert late_member.absent_days == 0.0
    assert half_member.absent_days == 0.5
    assert late_member.expected_hours > half_member.expected_hours
    assert late_member.average < half_member.average, \
        "being late must not flatter the average"
    assert late_member.late_count == 1
    assert half_member.late_count == 0


def test_the_report_carries_the_count_up_to_department_and_company():
    roster = [RosterEntry("quinlan", "Quinlan", "CSQA"),
              RosterEntry("tremont", "Tremont", "CSQA")]
    report = build_report(
        ledger_rows=[LedgerRow("quinlan", WINDOW[0], 7.0),
                     LedgerRow("tremont", WINDOW[0], 7.0)],
        leaves=[leave("quinlan", "LateIn/EarlyOut", WINDOW[1]),
                leave("tremont", "LateIn/EarlyOut", WINDOW[1]),
                leave("tremont", "LateIn/EarlyOut", WINDOW[2])],
        calendar_entries=[], roster=roster, monday=MONDAY, settings=S)

    assert report.late_total == 3
    assert report.departments[0].late_count == 3


def test_a_clean_week_records_no_lates():
    roster = [RosterEntry("quinlan", "Quinlan", "CSQA")]
    report = build_report(
        ledger_rows=[LedgerRow("quinlan", WINDOW[0], 7.0)], leaves=[],
        calendar_entries=[], roster=roster, monday=MONDAY, settings=S)
    assert report.late_total == 0
    assert report.members[0].late_count == 0


def test_the_weight_map_is_the_only_place_the_zero_lives():
    """Guards against the weight being re-inlined somewhere as a special case."""
    assert LEAVE_WEIGHTS[LATE] == 0.0
    assert set(LEAVE_WEIGHTS) == {"leave", "absent", "sick", LATE}
