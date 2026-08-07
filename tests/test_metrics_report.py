from __future__ import annotations

from datetime import date

import pytest

from wtr.core.assemble import build_report
from wtr.core.metrics import occurrence_and_average
from wtr.core.model import CalendarEntry, LeaveRecord, LedgerRow, RosterEntry, Settings

S = Settings()
JAN26 = date(2026, 1, 26)
ROSTER = [
    RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
    RosterEntry("shaymilan", "Shay Milan", "Business Services"),
    RosterEntry("slena", "Tessa Lena", "SQA"),
    RosterEntry("tremont", "Tremont Eastwood", "SQA"),
    RosterEntry("wynn", "Wynn Riley", "Management", included=False),
]


def hrs(user, day_offset, amount, monday=JAN26):
    return LedgerRow(user, date.fromordinal(monday.toordinal() + day_offset), amount)


# ----------------------------------------------------------------- occurrence / S

def test_occurrence_counts_weeks_below_the_threshold():
    r, s = occurrence_and_average(6.0, [6.5, 8.0, 9.0], S)
    assert r == 2
    assert s == pytest.approx((6.0 + 6.5 + 8.0 + 9.0) / 4)


def test_occurrence_is_zero_and_s_is_none_when_nothing_is_below():
    r, s = occurrence_and_average(7.5, [7.1, 8.0, 9.0], S)
    assert r == 0
    assert s is None          # column S is populated only when R > 0


def test_exactly_seven_is_not_below_seven():
    r, _ = occurrence_and_average(7.0, [7.0, 7.0, 7.0], S)
    assert r == 0


def test_na_entries_are_ignored_by_both_r_and_s():
    """slena: M is N/A, and one prior week is N/A too."""
    r, s = occurrence_and_average(None, [7.6, None, 9.0], S)
    assert r == 0
    assert s is None
    r2, s2 = occurrence_and_average(None, [6.0, None, 9.0], S)
    assert r2 == 1
    assert s2 == pytest.approx((6.0 + 9.0) / 2)


def test_all_four_weeks_below_threshold_gives_four():
    r, _ = occurrence_and_average(6.1, [6.9, 6.9, 2.7], S)
    assert r == 4


# ----------------------------------------------------------------- build_report

def test_build_report_groups_by_department_and_sorts_predictably():
    rows = [hrs("oakes", 0, 7.0), hrs("shaymilan", 0, 7.0), hrs("tremont", 0, 7.0)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    assert [d.name for d in rep.departments] == ["Business Services", "SQA"]
    assert [m.username for m in rep.departments[0].members] == ["oakes", "shaymilan"]
    assert len(rep.window) == 6


def test_excluded_roster_members_never_appear():
    rows = [hrs("oakes", 0, 7.0), hrs("wynn", 0, 8.0)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    assert "Management" not in [d.name for d in rep.departments]
    assert "wynn" not in [m.username for m in rep.members]


def test_a_member_with_no_hours_still_gets_a_row():
    """slena logged nothing all week; only the roster can put him on the sheet."""
    rep = build_report(ledger_rows=[hrs("tremont", 0, 7.0)], leaves=[],
                       calendar_entries=[], roster=ROSTER, monday=JAN26, settings=S)
    sqa = next(d for d in rep.departments if d.name == "SQA")
    assert sorted(m.username for m in sqa.members) == ["slena", "tremont"]


def test_a_member_with_zero_hours_and_no_leave_is_still_counted_via_build_report():
    """member_row already proves average == 0.0 (not None) for a no-hours,
    no-leave member when called directly (test_metrics_members.py) - but that
    only exercises member_row itself, not build_report's own construction of
    the member row from it. A call-site guard added to build_report that
    treats "no hours and no absences" as N/A would move this member's average
    from 0.0 to None, silently dropping them from team_count and pulling the
    department's per_head_average up as if the non-reporting person simply
    wasn't there. This goes through build_report end to end, the way a real
    refactor at that call site would be exercised."""
    rows = [hrs("tremont", 0, 7.0)]     # slena: no hours logged, no leave either
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    sqa = next(d for d in rep.departments if d.name == "SQA")
    slena = next(m for m in sqa.members if m.username == "slena")

    assert slena.average == pytest.approx(0.0)
    assert slena.is_reporting is True
    assert sqa.team_count == 2
    assert sqa.per_head_average == pytest.approx(sqa.average_sum / 2)


def test_department_and_grand_totals_are_sums_of_their_children():
    rows = [hrs("oakes", 0, 7.02), hrs("oakes", 1, 6.58),
            hrs("shaymilan", 0, 7.32), hrs("tremont", 0, 7.26)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    bs = next(d for d in rep.departments if d.name == "Business Services")
    assert bs.grand_total == pytest.approx(7.02 + 6.58 + 7.32)
    assert bs.hours[JAN26] == pytest.approx(7.02 + 7.32)
    assert rep.grand_total == pytest.approx(7.02 + 6.58 + 7.32 + 7.26)


def test_team_count_excludes_members_whose_average_is_na():
    """SQA's legacy divisor of 14 was 15 members minus slena, whose M is N/A."""
    leaves = [LeaveRecord("slena", "Leave", JAN26, date(2026, 1, 30))]
    rep = build_report(ledger_rows=[hrs("tremont", 0, 7.0)], leaves=leaves,
                       calendar_entries=[], roster=ROSTER, monday=JAN26, settings=S)
    sqa = next(d for d in rep.departments if d.name == "SQA")
    assert sqa.team_count == 1
    assert sqa.per_head_average == pytest.approx(sqa.average_sum / 1)


def test_per_head_average_is_the_sum_of_member_averages_over_team_count():
    rows = [hrs("oakes", 0, 7.0), hrs("shaymilan", 0, 14.0)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    bs = next(d for d in rep.departments if d.name == "Business Services")
    expected_sum = 7.0 / 4.86 + 14.0 / 4.86
    assert bs.average_sum == pytest.approx(expected_sum)
    assert bs.per_head_average == pytest.approx(expected_sum / 2)


def test_a_holiday_reduces_regular_days_for_every_row():
    """Feb 2-7 2026 with Kashmir Day on the 5th -> 3.86 everywhere."""
    feb2 = date(2026, 2, 2)
    entry = CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "Offshore")
    rep = build_report(ledger_rows=[hrs("oakes", 0, 7.0, feb2)], leaves=[],
                       calendar_entries=[entry], roster=ROSTER, monday=feb2, settings=S)
    assert all(m.regular_days == pytest.approx(3.86) for m in rep.members)
    assert rep.holidays_applied == [entry]


def test_prior_week_labels_and_history_are_populated():
    rows = [hrs("oakes", 0, 7.0)]
    prior = [LedgerRow("oakes", date(2026, 1, 19), 20.0),      # week -1
             LedgerRow("oakes", date(2026, 1, 12), 40.0)]      # week -2
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S,
                       prior_ledger_rows=rows + prior)
    assert rep.prior_week_labels == ["01-19 to 01-24", "01-12 to 01-17", "01-05 to 01-10"]
    oakes = next(m for m in rep.members if m.username == "oakes")
    assert oakes.history[0] == pytest.approx(20.0 / 4.86)
    assert oakes.history[1] == pytest.approx(40.0 / 4.86)
    # week -3: no hours logged and no leave record -> no evidence, not a zero
    assert oakes.history[2] is None


def test_selection_filters_rows_and_recomputes_rollups():
    rows = [hrs("oakes", 0, 7.0), hrs("shaymilan", 0, 21.0), hrs("tremont", 0, 7.0)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S,
                       selected={"oakes", "shaymilan"})
    assert [d.name for d in rep.departments] == ["Business Services"]
    assert rep.grand_total == pytest.approx(28.0)
    # the unfiltered figure is still recorded so the selection can be read in context
    assert rep.company_wide["grand_total"] == pytest.approx(35.0)
    assert rep.company_wide["member_count"] == 4


def test_sunday_hours_are_reported_as_a_deviation():
    rows = [hrs("oakes", 0, 7.0), LedgerRow("oakes", date(2026, 1, 25), 3.5)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    assert rep.sunday_hours_excluded == pytest.approx(3.5)
    assert any(d.kind == "sunday_hours" for d in rep.deviations)


def test_unknown_ledger_and_leave_users_reach_the_deviation_log():
    rows = [hrs("oakes", 0, 7.0), hrs("nolan", 0, 6.0)]
    leaves = [LeaveRecord("reviewer-b", "Leave", JAN26, JAN26)]
    rep = build_report(ledger_rows=rows, leaves=leaves, calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    kinds = {d.kind for d in rep.deviations}
    assert "unknown_ledger_user" in kinds
    assert "unknown_leave_user" in kinds


def test_history_window_anomalies_are_tagged_with_their_week_label():
    """An unrecognised leave type in a prior week still reaches the log, tagged.

    oakes's Bereavement record falls only in week -1 (Jan 19-24), so it changes
    that week's average (which feeds O/P/Q and then R/S on this report) and must
    leave a trace naming that week. reviewer-b's leave is a current-week anomaly and
    carries no such tag.
    """
    leaves = [
        LeaveRecord("oakes", "Bereavement", date(2026, 1, 19), date(2026, 1, 19)),
        LeaveRecord("reviewer-b", "Leave", JAN26, JAN26),
    ]
    rep = build_report(ledger_rows=[hrs("oakes", 0, 7.0)], leaves=leaves,
                       calendar_entries=[], roster=ROSTER, monday=JAN26, settings=S)

    history_dev = next(d for d in rep.deviations if d.kind == "unknown_leave_type")
    assert history_dev.subject == "[01-19 to 01-24] oakes 'Bereavement'"

    current_dev = next(d for d in rep.deviations if d.kind == "unknown_leave_user")
    assert "[" not in current_dev.subject

    # current-week deviations precede history ones in the merged log
    assert rep.deviations.index(current_dev) < rep.deviations.index(history_dev)


def test_prior_window_sunday_hours_are_surfaced_as_a_deviation():
    """A prior week's Sunday hours must not vanish silently the way the current
    week's already do not: they feed that week's average via
    _averages_for_window, which then feeds O/P/Q and, from there, R."""
    prior = [hrs("oakes", 0, 7.0), LedgerRow("oakes", date(2026, 1, 18), 3.5)]  # Sunday before week -1
    rep = build_report(ledger_rows=[hrs("oakes", 0, 7.0)], leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S, prior_ledger_rows=prior)

    dev = next(d for d in rep.deviations if d.kind == "sunday_hours" and "01-19" in d.subject)
    assert "2026-01-18" in dev.subject
    assert "3.50" in dev.detail


def test_calendar_entries_ignored_reach_the_deviation_log_and_do_not_move_regular_days():
    """A location that misses the exact-match test (here, wrong case) must not
    silently keep Regular Days at baseline with nothing to explain it."""
    feb2 = date(2026, 2, 2)
    entry = CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "OFFSHORE")
    rep = build_report(ledger_rows=[hrs("oakes", 0, 7.0, feb2)], leaves=[],
                       calendar_entries=[entry], roster=ROSTER, monday=feb2, settings=S)

    dev = next(d for d in rep.deviations if d.kind == "calendar_entry_ignored")
    assert dev.subject == "Kashmir Day"
    assert "2026-02-05" in dev.detail and "OFFSHORE" in dev.detail
    assert all(m.regular_days == pytest.approx(4.86) for m in rep.members)


def test_calendar_entries_ignored_in_a_prior_window_are_tagged_with_that_week():
    """Prior windows run through the identical pipeline, so a bad calendar
    entry there must not go missing just because it isn't in the current week."""
    entry = CalendarEntry("Bad Loc", "Holiday", date(2026, 1, 19), "OFFSHORE")
    rep = build_report(ledger_rows=[hrs("oakes", 0, 7.0)], leaves=[],
                       calendar_entries=[entry], roster=ROSTER, monday=JAN26, settings=S)

    dev = next(d for d in rep.deviations if d.kind == "calendar_entry_ignored")
    assert dev.subject == "[01-19 to 01-24] Bad Loc"


def test_settings_used_is_recorded_on_the_report():
    custom = Settings(regular_days_baseline=5.0, standard_hours=8.0)
    rep = build_report(ledger_rows=[hrs("oakes", 0, 8.0)], leaves=[],
                       calendar_entries=[], roster=ROSTER, monday=JAN26, settings=custom)
    assert rep.settings_used is custom
    assert next(m for m in rep.members if m.username == "oakes").regular_days == 5.0


def test_averages_for_window_docstring_states_the_na_residual_honestly():
    """Item 9: the residual must be documented where the ambiguity actually
    lives, not asserted away — a None here cannot distinguish 'no data' from
    'employed and logged nothing', and the docstring must say so."""
    from wtr.core.assemble import _averages_for_window
    doc = _averages_for_window.__doc__ or ""
    assert "cannot distinguish" in doc or "cannot tell" in doc
    # Assert the docstring names the REMEDY, not a phase label. It previously
    # required the literal "Phase 2", which went stale the moment Phase 2 shipped
    # without delivering coverage dates -- and a docstring that claims work is
    # done when it is not is worse than one that admits the gap.
    assert "coverage dates" in doc
    assert "not delivered" in doc or "not yet delivered" in doc.lower()


def test_uncovered_history_weeks_are_none_not_zero():
    """A healthy current week with no history data at all must not fabricate a red flag.

    Before this fix, a history week with no rows and no leave records averaged
    0.0 (evidence of zero), which occurrence_and_average then counted as a
    sub-threshold week -- exactly what would happen to a new joiner for every
    week before they were employed.
    """
    rows = [hrs("oakes", 0, 40.0)]     # 40.0 / 4.86 ~= 8.23/day, well above the threshold
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    oakes = next(m for m in rep.members if m.username == "oakes")
    assert oakes.history == [None, None, None]
    assert oakes.occurrence == 0
    assert oakes.avg_4wk is None


def test_a_leave_record_with_no_hours_in_a_prior_window_still_averages_numerically():
    """Employed and absent is real information; it must not collapse to N/A.

    This is the boundary the fix must not cross: no hours AND no leave records
    means no evidence, but a leave record alone is evidence enough to compute a
    numeric average for that week.
    """
    leaves = [LeaveRecord("slena", "Leave", date(2026, 1, 19), date(2026, 1, 19))]  # week -1
    rep = build_report(ledger_rows=[hrs("tremont", 0, 7.0)], leaves=leaves,
                       calendar_entries=[], roster=ROSTER, monday=JAN26, settings=S)
    slena = next(m for m in rep.members if m.username == "slena")
    assert slena.history[0] is not None
    assert slena.history[0] == pytest.approx(0.0 / 3.86)


def test_an_excluded_member_who_logged_hours_is_flagged_every_run():
    """Their hours are correctly absent from the sheet -- the silence was the bug.

    merge_portal_users stores a new joiner with included=False, so the
    roster_department_unknown deviation fires on the FIRST run only; from run 2
    they match by username and nothing flags them again. build_alias_map covers
    the whole roster, so their rows resolve cleanly and never raise
    unknown_ledger_user either. Their hours then vanish from their department,
    the Grand Total and the company-wide figure with no trace -- and a new
    joiner is exactly the person this report is most likely to be assessing.
    """
    from datetime import date

    from wtr.core.assemble import build_report
    from wtr.core.model import LedgerRow, RosterEntry, Settings

    monday = date(2026, 1, 26)
    roster = [RosterEntry("moretti", "Moretti Zion", "Development"),
              RosterEntry("newjoiner", "New Joiner", "", included=False)]
    rows = [LedgerRow("moretti", monday, 7.5),
            LedgerRow("newjoiner", monday, 24.0)]
    report = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                         roster=roster, monday=monday, settings=Settings())

    flagged = [d for d in report.deviations
               if d.kind == "excluded_member_logged_hours"]
    assert len(flagged) == 1
    assert flagged[0].subject == "newjoiner"
    assert "24.00" in flagged[0].detail
    # Still correctly excluded from the sheet itself.
    assert [m.username for m in report.members] == ["moretti"]


# ----------------------------------------------------------------- progress hook

def _report_with(progress):
    """A run with real history data behind it, so all four windows -- current
    week plus three prior -- actually get computed rather than short-circuited."""
    rows = [hrs("oakes", 0, 7.0), hrs("shaymilan", 0, 7.0), hrs("tremont", 0, 7.0)]
    prior = [LedgerRow("oakes", date(2026, 1, 19), 20.0),
             LedgerRow("oakes", date(2026, 1, 12), 40.0)]
    return build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                        roster=ROSTER, monday=JAN26, settings=S,
                        prior_ledger_rows=rows + prior, progress=progress)


def _raise_on_second_call():
    """Fails on the SECOND call, not the first -- so the test exercises a
    callback that behaves correctly once and then breaks mid-run, which is
    what a closed GUI window or a dead Qt signal actually looks like."""
    state = {"n": 0}

    def cb(label, done, total):
        state["n"] += 1
        if state["n"] == 2:
            raise RuntimeError("progress callback is gone")
    return cb


def test_progress_reports_each_history_window_and_the_current_week():
    """Four windows are computed; the GUI shows which one is in flight."""
    calls = []
    _report_with(progress=lambda label, done, total: calls.append((label, done, total)))
    labels = [c[0] for c in calls]
    assert any("current" in l.lower() for l in labels)
    assert sum(1 for l in labels if "history" in l.lower()) == 3
    # Monotonic and bounded -- and strengthened past the brief's version, which
    # only checked non-decreasing order: a callback that reported every step as
    # done=0 (a real bug -- the GUI's progress bar would never move) would still
    # satisfy `== sorted(...)`, since a constant list is trivially its own sort.
    # Requiring as many distinct `done` values as calls rules that out.
    assert [c[1] for c in calls] == sorted(c[1] for c in calls)
    assert len({c[1] for c in calls}) == len(calls)
    assert all(0 <= done <= total for _, done, total in calls)
    # `total` is the same denominator throughout a single run -- a GUI progress
    # bar cannot track a moving target.
    assert len({c[2] for c in calls}) == 1


def test_progress_is_optional_and_omitting_it_changes_nothing():
    """Every existing caller passes nothing; the output must be identical."""
    a = _report_with(progress=None)
    b = _report_with(progress=lambda *args: None)
    assert [m.grand_total for m in a.members] == [m.grand_total for m in b.members]
    assert [d.kind for d in a.deviations] == [d.kind for d in b.deviations]


def test_a_raising_progress_callback_does_not_corrupt_the_report():
    """A GUI callback that throws (a closed window, a dead signal) must not
    silently swallow the error and hand back a half-built report -- it must
    propagate cleanly, so the caller learns its own callback is broken instead
    of trusting numbers that stopped updating partway through."""
    with pytest.raises(RuntimeError):
        _report_with(progress=_raise_on_second_call())


def test_an_excluded_member_with_no_hours_is_not_flagged():
    """Management is excluded by design and logs nothing; no noise for them."""
    from datetime import date

    from wtr.core.assemble import build_report
    from wtr.core.model import LedgerRow, RosterEntry, Settings

    monday = date(2026, 1, 26)
    roster = [RosterEntry("moretti", "Moretti Zion", "Development"),
              RosterEntry("wynn", "Wynn Riley", "Management", included=False)]
    report = build_report(ledger_rows=[LedgerRow("moretti", monday, 7.5)],
                         leaves=[], calendar_entries=[], roster=roster,
                         monday=monday, settings=Settings())
    assert not [d for d in report.deviations
                if d.kind == "excluded_member_logged_hours"]


# --- billable split ------------------------------------------------------

def _split_report(**kw):
    """One billable-heavy member and one wholly non-billable member."""
    from datetime import timedelta

    from wtr.core.assemble import build_report
    from wtr.core.model import LedgerRow, RosterEntry as RE, Settings as S

    monday = date(2026, 1, 26)
    rows = []
    for d in range(6):
        rows.append(LedgerRow("moretti", monday + timedelta(days=d), 5.0, billable=True))
        rows.append(LedgerRow("moretti", monday + timedelta(days=d), 2.5, billable=False))
        rows.append(LedgerRow("slena", monday + timedelta(days=d), 6.0, billable=False))
    defaults = dict(ledger_rows=rows, leaves=[], calendar_entries=[],
                    roster=[RE("moretti", "K", "Development"), RE("slena", "S", "SQA")],
                    monday=monday, settings=S())
    defaults.update(kw)
    return build_report(**defaults)


def test_every_member_split_reconciles_with_their_grand_total():
    """Drift here means hours vanished from one side or were double-counted, and
    the Grand Total is a figure the team already trusts."""
    for m in _split_report().members:
        assert (m.billable_hours + m.nonbillable_hours
                == pytest.approx(m.grand_total)), m.username


def test_the_split_values_are_right_not_merely_self_consistent():
    """A split of (grand_total, 0) would reconcile and still be wrong."""
    by_name = {m.username: m for m in _split_report().members}
    assert by_name["moretti"].billable_hours == pytest.approx(30.0)     # 5.0 x 6
    assert by_name["moretti"].nonbillable_hours == pytest.approx(15.0)  # 2.5 x 6
    assert by_name["slena"].billable_hours == pytest.approx(0.0)
    assert by_name["slena"].nonbillable_hours == pytest.approx(36.0)


def test_department_totals_reconcile_and_derive_from_members():
    report = _split_report()
    for dept in report.departments:
        assert (dept.billable_hours + dept.nonbillable_hours
                == pytest.approx(dept.grand_total)), dept.name
        assert dept.billable_hours == pytest.approx(
            sum(m.billable_hours for m in dept.members))


def test_company_totals_reconcile_with_the_report_grand_total():
    report = _split_report()
    assert (report.billable_total + report.nonbillable_total
            == pytest.approx(report.grand_total))
    assert report.billable_total == pytest.approx(30.0)


def test_the_split_covers_only_the_selected_people():
    """The user asked for the split over the people chosen for the report, not
    the whole company."""
    report = _split_report(selected={"moretti"})
    assert [m.username for m in report.members] == ["moretti"]
    assert report.billable_total == pytest.approx(30.0)
    assert report.nonbillable_total == pytest.approx(15.0)


def test_hours_outside_the_window_are_not_in_the_split():
    """The export carries the whole year; only this week's hours belong here."""
    from datetime import timedelta

    from wtr.core.model import LedgerRow

    monday = date(2026, 1, 26)
    rows = [LedgerRow("moretti", monday, 5.0, billable=True),
            LedgerRow("moretti", monday - timedelta(days=30), 99.0, billable=True)]
    report = _split_report(ledger_rows=rows)
    moretti = [m for m in report.members if m.username == "moretti"][0]
    assert moretti.billable_hours == pytest.approx(5.0)


def test_an_alias_lands_on_one_person_in_the_split_too():
    """Duarte.Patel and A.Patel are one person. If the split resolved aliases
    differently from hours_grid, someone's split would contradict their own
    Grand Total."""
    from wtr.core.assemble import build_report
    from wtr.core.model import LedgerRow, RosterEntry as RE, Settings as S

    monday = date(2026, 1, 26)
    report = build_report(
        ledger_rows=[LedgerRow("Duarte.Patel", monday, 4.0, billable=True),
                     LedgerRow("A.Patel", monday, 3.0, billable=False)],
        leaves=[], calendar_entries=[],
        roster=[RE("A.Patel", "Duarte Patel", "CSQA", aliases=("Duarte.Patel",))],
        monday=monday, settings=S())
    patel = report.members[0]
    assert patel.billable_hours == pytest.approx(4.0)
    assert patel.nonbillable_hours == pytest.approx(3.0)
    assert patel.billable_hours + patel.nonbillable_hours == pytest.approx(patel.grand_total)
