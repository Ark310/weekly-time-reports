from __future__ import annotations

from wtr.core.model import DeptRow, Settings


def test_settings_defaults_match_the_spec():
    s = Settings()
    assert s.regular_days_baseline == 4.86
    assert s.standard_hours == 7.0
    assert s.half_day_weight == 0.5
    # The RED edge, below the standard day, so the amber band between them is
    # not empty. Setting both to 7.0 collapses amber to nothing.
    assert s.red_threshold == 6.9
    assert s.red_threshold < s.standard_hours
    assert s.holiday_locations == frozenset({"Offshore", "Karachi"})


def test_settings_is_frozen():
    import dataclasses
    import pytest

    s = Settings()
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.standard_hours = 8.0  # type: ignore[misc]


def test_settings_overrides_are_honoured():
    s = Settings(regular_days_baseline=5.0, standard_hours=8.0)
    assert s.regular_days_baseline == 5.0
    assert s.standard_hours == 8.0
    assert s.half_day_weight == 0.5


from datetime import date

from wtr.core.model import (
    Absence, CalendarEntry, DeptRow, Deviation, LeaveRecord, LedgerRow,
    MemberRow, RosterEntry, WeeklyReport,
)


def _member(username="x", average=7.5, department="SQA") -> MemberRow:
    return MemberRow(
        username=username, department=department, hours={}, markers={},
        grand_total=0.0, regular_days=4.86, absent_days=0.0,
        days_reported=4.86, average=average,
    )


def test_inputs_construct_with_expected_fields():
    assert LedgerRow(user="moretti", day=date(2026, 1, 26), duration=7.07).duration == 7.07
    assert LeaveRecord("quinlan", "Leave", date(2026, 7, 27), date(2026, 8, 7)).leave_type == "Leave"
    assert CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "Offshore").location == "Offshore"
    r = RosterEntry("A.Patel", "Duarte Patel", "CSQA", aliases=("Duarte.Patel",))
    assert r.included is True and r.aliases == ("Duarte.Patel",)
    assert Absence(0.5, "HALF DAY").weight == 0.5
    assert Deviation("unknown_user", "nolan", "not on roster").kind == "unknown_user"


def test_is_reporting_tracks_a_numeric_average():
    assert _member(average=7.5).is_reporting is True
    assert _member(average=0.0).is_reporting is True     # zero hours is still reporting
    assert _member(average=None).is_reporting is False   # N/A -> excluded from TeamCount


def test_report_model_holds_departments_and_window():
    window = [date(2026, 1, d) for d in range(26, 32)]
    dept = DeptRow(name="SQA", hours={}, grand_total=0.0, members=[_member()])
    rep = WeeklyReport(window=window, departments=[dept], settings_used=None)
    assert len(rep.window) == 6
    assert rep.departments[0].members[0].username == "x"
    assert rep.deviations == []
    assert rep.prior_week_labels == []


def test_the_version_is_read_from_one_place():
    """The header subtitle, the splash and the PDF footer all read wtr.__version__.
    A hard-coded copy anywhere would drift and misreport what produced a report."""
    import re
    from pathlib import Path

    from wtr import __version__

    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__), __version__

    root = Path(__file__).parent.parent
    for module in ("wtr/gui/main_window.py", "wtr/gui/splash.py"):
        source = (root / module).read_text(encoding="utf-8")
        assert "__version__" in source, f"{module} should read the shared version"
        assert f'"{__version__}"' not in source, \
            f"{module} hard-codes the version instead of importing it"


def test_a_department_with_no_members_has_no_average_and_does_not_divide_by_zero():
    """Noted as a test gap. `per_head_average` divides by `team_count`.

    An empty department is reachable -- deselect everyone in one team -- and a
    ZeroDivisionError there would take the whole report down over a team nobody
    asked about.
    """
    empty = DeptRow("Deployment", {}, 0.0, [])
    assert empty.team_count == 0
    assert empty.per_head_average is None
    assert empty.average_sum == 0.0
    assert empty.actual_hours == 0.0
    assert empty.expected_hours == 0.0
    assert empty.billable_hours == 0.0
    assert empty.nonbillable_hours == 0.0
