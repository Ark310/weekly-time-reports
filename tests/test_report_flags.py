"""The flag derivation, and the guarantee that it agrees with the grid's colours."""
from __future__ import annotations

from datetime import date

import pytest

from wtr.core.model import DeptRow, MemberRow, Settings, WeeklyReport
from wtr.core.report_flags import (
    AVERAGE_BELOW, AVERAGE_NEAR_MISS, DIFFERENCE_SHORT,
    PRIOR_WEEK_BELOW, REPEAT_NON_COMPLIANCE, flagged_members, flags_for_member,
    flags_for_report, summarise,
)

S = Settings()
WINDOW = [date(2026, 8, 17 + i) for i in range(6)]


def member(name="u", *, average=7.5, regular=4.86, absent=0.0, total=None,
           expected=None, history=(None, None, None), occurrence=0):
    reported = max(regular - absent, 0.0)
    grand = reported * average if total is None else total
    return MemberRow(name, "SQA", {}, {}, grand, regular, absent, reported,
                     average,
                     expected_hours=reported * 7.0 if expected is None else expected,
                     history=list(history), occurrence=occurrence)


def kinds(flags):
    return [f.kind for f in flags]


# --- the average, two tiers ------------------------------------------------

def test_an_average_well_below_the_threshold_is_a_red_average_flag():
    flags = flags_for_member(member(average=5.2), S)
    average = next(f for f in flags if f.kind == AVERAGE_BELOW)
    assert average.severity == "red"
    assert average.column == "O"
    assert "5.20 h/day" in average.detail


def test_an_average_just_below_the_threshold_is_amber_not_red():
    flags = flags_for_member(member(average=6.95), S)
    assert AVERAGE_NEAR_MISS in kinds(flags)
    assert AVERAGE_BELOW not in kinds(flags)
    near = next(f for f in flags if f.kind == AVERAGE_NEAR_MISS)
    assert near.severity == "amber"


def test_the_tier_boundary_is_the_red_flag_threshold_itself():
    """The operator's own words: below 6.90 is red, 6.90 or greater is amber.

    Both edges are settings -- red_threshold and standard_hours -- so this uses the
    operator's real configuration rather than a constant. An earlier version derived
    the red edge as `red_threshold - 0.1`, which turned their 6.90 into 6.80.
    """
    live = Settings(red_threshold=6.90, standard_hours=7.00)
    assert AVERAGE_BELOW in kinds(flags_for_member(member(average=6.89), live))
    assert AVERAGE_NEAR_MISS in kinds(flags_for_member(member(average=6.90), live))
    assert AVERAGE_NEAR_MISS in kinds(flags_for_member(member(average=6.99), live))
    clean = kinds(flags_for_member(member(average=7.00), live))
    assert AVERAGE_BELOW not in clean and AVERAGE_NEAR_MISS not in clean


def test_an_average_at_a_standard_day_is_not_flagged_at_all():
    flags = flags_for_member(member(average=S.standard_hours), S)
    assert AVERAGE_BELOW not in kinds(flags)
    assert AVERAGE_NEAR_MISS not in kinds(flags)


def test_an_na_average_raises_no_average_flag():
    """A fully absent member has no average and cannot be short of one.

    Flagging them would put the one person who is provably NOT at fault -- approved
    leave for the whole week -- at the top of a list of people to ask about.
    """
    away = MemberRow("away", "SQA", {}, {}, 0.0, 4.86, 4.86, 0.0, None,
                     expected_hours=0.0)
    assert kinds(flags_for_member(away, S)) == []


# --- the difference --------------------------------------------------------

def test_fewer_hours_than_expected_is_flagged_with_the_shortfall_spelled_out():
    short = member(total=31.60, expected=34.02)
    flag = next(f for f in flags_for_member(short, S) if f.kind == DIFFERENCE_SHORT)
    assert flag.column == "N"
    assert flag.value == pytest.approx(-2.42)
    assert "31.60 h logged against 34.02 h expected" in flag.detail
    assert "2.42 h short" in flag.detail


def test_meeting_the_expectation_exactly_is_not_a_shortfall():
    assert DIFFERENCE_SHORT not in kinds(
        flags_for_member(member(total=34.02, expected=34.02), S))


def test_a_surplus_is_not_flagged():
    assert DIFFERENCE_SHORT not in kinds(
        flags_for_member(member(total=40.0, expected=34.02), S))


def test_a_good_average_on_a_short_week_can_still_owe_hours():
    """The pair working together, which is why both columns exist.

    8.00 h/day over 3 reportable days clears the daily threshold and is still 10 h
    short of the week's expectation. One rule alone misses this entirely.
    """
    juggler = member(average=8.0, absent=1.86, total=24.0, expected=34.02)
    found = kinds(flags_for_member(juggler, S))
    assert AVERAGE_BELOW not in found and AVERAGE_NEAR_MISS not in found
    assert DIFFERENCE_SHORT in found


# --- repeat non-compliance -------------------------------------------------

def test_three_bad_weeks_escalate_to_red_and_two_stay_amber():
    """Matching the grid's amber_rule(1) / strong_red_rule(2) on column T."""
    red = next(f for f in flags_for_member(member(occurrence=3), S)
               if f.kind == REPEAT_NON_COMPLIANCE)
    amber = next(f for f in flags_for_member(member(occurrence=2), S)
                 if f.kind == REPEAT_NON_COMPLIANCE)
    assert red.severity == "red"
    assert amber.severity == "amber"
    assert red.column == amber.column == "T"


def test_one_bad_week_is_not_a_repeat():
    assert REPEAT_NON_COMPLIANCE not in kinds(flags_for_member(member(occurrence=1), S))


# --- prior weeks -----------------------------------------------------------

def test_a_prior_week_below_the_threshold_is_flagged_in_its_own_column():
    flags = [f for f in flags_for_member(member(history=(6.1, 7.4, 6.9)), S,
                                         ["wk-1", "wk-2", "wk-3"])
             if f.kind == PRIOR_WEEK_BELOW]
    assert [f.column for f in flags] == ["Q", "S"], "7.40 in R is not below 7.00"
    assert "wk-1" in flags[0].detail


def test_a_prior_week_with_no_data_is_not_flagged():
    """N/A cannot distinguish "no data" from "logged nothing", so it is not a flag."""
    assert PRIOR_WEEK_BELOW not in kinds(
        flags_for_member(member(history=(None, None, None)), S))


# --- report level ----------------------------------------------------------

def _report(members):
    return WeeklyReport(WINDOW, [DeptRow("SQA", {}, 0.0, members)], S,
                        prior_week_labels=["wk-1", "wk-2", "wk-3"])


def test_a_clean_week_produces_no_flags():
    assert flags_for_report(_report([member("fine", average=7.6)])) == []


def test_flags_follow_the_sheets_own_row_order():
    """Somebody cross-checking a red row is reading DOWN the grid.

    Sorted by severity instead, they would have to hunt for the row they are
    looking at -- which is the only reason to open this list.
    """
    report = _report([member("first", average=5.0), member("second", average=5.0)])
    assert [f.user for f in flags_for_report(report)][:1] == ["first"]
    users = [f.user for f in flags_for_report(report)]
    assert users.index("first") < users.index("second")


def test_the_strongest_signal_comes_first_within_one_member():
    flags = flags_for_member(member(average=5.0, occurrence=4,
                                    history=(6.0, 6.0, 6.0)), S)
    assert flags[0].kind == REPEAT_NON_COMPLIANCE


def test_the_summary_counts_highlights_and_says_so():
    """One member below the threshold is highlighted in BOTH O and N.

    The counts overlap on purpose, so their sum is a count of cells, never of
    people -- reading it as a headcount overstates the problem.
    """
    report = _report([member("one", average=5.0)])
    flags = flags_for_report(report)
    counts = dict(summarise(flags))
    assert counts[AVERAGE_BELOW] == 1
    assert counts[DIFFERENCE_SHORT] == 1
    assert sum(counts.values()) > len(flagged_members(flags))


def test_flagged_members_are_distinct():
    report = _report([member("one", average=5.0, occurrence=4)])
    assert flagged_members(flags_for_report(report)) == ["one"]


def test_the_two_tier_edges_move_independently():
    """They are two settings, so they can be set apart or together.

    Widening the gap must widen the amber band, not shift a fixed-width one.
    """
    wide = Settings(red_threshold=6.0, standard_hours=7.0)
    assert AVERAGE_BELOW in kinds(flags_for_member(member(average=5.99), wide))
    assert AVERAGE_NEAR_MISS in kinds(flags_for_member(member(average=6.5), wide))
    assert AVERAGE_NEAR_MISS in kinds(flags_for_member(member(average=6.99), wide))

    narrow = Settings(red_threshold=6.95, standard_hours=7.0)
    assert AVERAGE_BELOW in kinds(flags_for_member(member(average=6.94), narrow))
    assert AVERAGE_NEAR_MISS in kinds(flags_for_member(member(average=6.96), narrow))


def test_lowering_the_red_threshold_widens_amber_rather_than_moving_it():
    """`red_threshold` is the red/amber edge; `standard_hours` is the amber/clean one.

    Lowering the red edge to 6.0 while the standard day stays 7.0 makes 6.50 amber
    rather than red -- the band between them WIDENS. It does not slide, because it
    is not a fixed-width band: it is simply the space between two settings.

    The Difference is measured against Expected Hours, which comes from
    `standard_hours`, so a 6.50 average is still reported as short of a 7.00-hour
    day. Both are correct: one asks "is this person's daily rate acceptable", the
    other "did the week's hours arrive".
    """
    lenient = Settings(red_threshold=6.0, standard_hours=7.0)
    tiers = {AVERAGE_BELOW, AVERAGE_NEAR_MISS}

    def average_kinds(average):
        return [k for k in kinds(flags_for_member(member(average=average), lenient))
                if k in tiers]

    assert average_kinds(6.5) == [AVERAGE_NEAR_MISS]
    assert average_kinds(6.99) == [AVERAGE_NEAR_MISS]
    assert average_kinds(5.99) == [AVERAGE_BELOW]
    assert average_kinds(7.0) == []
    # And the shortfall against the 7.00-hour standard day is still reported.
    assert DIFFERENCE_SHORT in kinds(flags_for_member(member(average=6.5), lenient))
