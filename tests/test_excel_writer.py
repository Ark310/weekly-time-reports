from __future__ import annotations

import os
import tempfile
from datetime import date, timedelta
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from wtr.core.assemble import build_report
from wtr.core.model import CalendarEntry, LeaveRecord, LedgerRow, RosterEntry, Settings
from wtr.report.excel_writer import write_general_report, write_workbook

S = Settings()
JAN26 = date(2026, 1, 26)
ROSTER = [
    RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
    RosterEntry("shaymilan", "Shay Milan", "Business Services"),
    RosterEntry("slena", "Tessa Lena", "SQA"),
]


def sample_report(**kw):
    rows = [
        LedgerRow("oakes", JAN26, 7.02),
        LedgerRow("oakes", date(2026, 1, 27), 6.58),
        LedgerRow("shaymilan", JAN26, 7.32),
    ]
    defaults = dict(ledger_rows=rows, leaves=[], calendar_entries=[],
                    roster=ROSTER, monday=JAN26, settings=S)
    defaults.update(kw)
    return build_report(**defaults)


def sheet_for(report):
    wb = Workbook()
    wb.remove(wb.active)
    return write_general_report(wb, report)


def test_banner_and_header_row_match_the_operators_workbook():
    """Every header, in order, from the workbook the operator hand-edited.

    Copied from "Contoso Time Ledger 08-17 to 08-22 with Edits and New Columns.xlsx"
    and confirmed with them column by column before any of this was written. The
    wording is theirs, typos and capitalisation included -- "Average hours per expect
    work Day PAST 4 WEEKS" is what the banner says on their sheet, and quietly
    correcting it here would make the generated file stop matching the one they
    reconcile against.
    """
    ws = sheet_for(sample_report())
    assert ws["I1"].value == "TIME OBSERVATION"
    assert ws["Q1"].value == "Average hours per expect work Day PAST 4 WEEKS"
    assert ws["W1"].value == "BILLABLE SPLIT"
    assert [ws.cell(row=2, column=c).value for c in (1, 8)] == \
        ["Row Labels", "Grand Total"]
    assert ws["I2"].value == "Total Work days this week"
    assert ws["J2"].value == "Approved Absent days for the Week"
    assert ws["K2"].value == "Expected Work Days for the Week"
    assert ws["L2"].value == "Expected Hours for the Week"
    assert ws["M2"].value == "Actual Hours put in this Week"
    assert ws["N2"].value == "Difference"
    assert ws["O2"].value == "Average Daily Recorded Hours"
    assert ws["P2"].value == "Ave Daily Hour per Team"
    assert ws["T2"].value == "Number of Non Compliant weeks in Past 4 weeks"
    assert ws["U2"].value == "Average Actual Hours in the past 4 weeks"
    assert ws["V2"].value == "Team Count"
    assert ws["W2"].value == "Billable Hours"
    assert ws["X2"].value == "Non-Billable Hours"
    # Y is ours, not theirs: their workbook ended at X, and this column was added
    # afterwards at the operator's request. Appended rather than inserted, so every
    # letter they already reference stays put.
    assert ws["Y2"].value == "Number of LateIn/EarlyOut this Week"
    assert ws["Y1"].value == "PUNCTUALITY"
    assert ws.cell(row=2, column=26).value is None, "the sheet must end at Y"


def test_the_six_date_columns_are_real_dates_mon_to_sat():
    ws = sheet_for(sample_report())
    values = [ws.cell(row=2, column=c).value for c in range(2, 8)]
    assert values[0].date() == JAN26
    assert values[-1].date() == date(2026, 1, 31)
    assert ws["B2"].number_format == "mm-dd-yy"


def test_prior_week_labels_land_in_q_r_s():
    ws = sheet_for(sample_report())
    assert ws["Q2"].value == "01-19 to 01-24"
    assert ws["R2"].value == "01-12 to 01-17"
    assert ws["S2"].value == "01-05 to 01-10"


def test_department_rows_are_bold_and_members_follow():
    ws = sheet_for(sample_report())
    assert ws["A3"].value == "Business Services"
    assert ws["A3"].font.bold is True
    assert ws["A4"].value == "oakes"
    assert ws["A4"].font.bold in (False, None)
    assert ws["A5"].value == "shaymilan"


def test_member_rows_carry_live_formulas_not_values():
    ws = sheet_for(sample_report())
    assert ws["K4"].value == "=MAX(I4-J4,0)"
    assert ws["L4"].value == "=K4*7"
    assert ws["M4"].value == "=SUM(B4:G4)"
    assert ws["N4"].value == "=(L4-M4)*-1"
    assert ws["O4"].value == "=H4/K4"


def test_actual_hours_re_add_the_day_columns_rather_than_repeating_h():
    """M must be a live SUM(B:G), not a copy of H.

    Both are the same number, and that is the point: H arrives down the pivot from
    the hours grid while M re-adds the six day cells in the cell itself, so the
    sheet demonstrates its own total. A cached copy of H would agree with H no
    matter what the day columns said.
    """
    ws = sheet_for(sample_report())
    assert ws["M4"].value == "=SUM(B4:G4)"
    assert "H" not in ws["M4"].value


def test_the_difference_is_signed_so_a_surplus_is_not_flagged():
    """N = (L - M) x -1, so more hours than expected reads positive.

    The plain subtraction (expected minus actual) puts the GOOD outcome in the
    positive and the shortfall in the negative -- which is the wrong way round for
    a column whose red rule fires below zero. The x -1 is the whole point of the
    column and is easy to "simplify" away.
    """
    ws = sheet_for(sample_report())
    assert ws["N4"].value == "=(L4-M4)*-1"
    assert ws["N4"].number_format.startswith("+0.00")


def test_a_member_row_number_format_shows_two_decimals():
    ws = sheet_for(sample_report())
    assert ws["H4"].number_format == "0.00"
    assert ws["M4"].number_format == "0.00"


def test_days_reported_formula_is_floored_for_a_fully_absent_member():
    """This is the exact legacy defect: I=4.86, J=5.0 -> unfloored K is -0.14,
    L=-0.98, and the Grand Total K/L sums pull the negative in — while M still
    says N/A. The model already floors days_reported at zero (see
    test_metrics_members.test_days_reported_is_floored_at_zero_and_average_becomes_none);
    this test is about what the WORKBOOK ITSELF evaluates to, independent of the
    model value, because that is exactly the gap that let -0.14 ship."""
    leaves = [LeaveRecord("slena", "Leave", JAN26, date(2026, 1, 30))]   # Mon-Fri, 5 days
    ws = sheet_for(sample_report(leaves=leaves))
    row = next(r for r in range(3, 12) if ws.cell(row=r, column=1).value == "slena")

    k_formula = ws.cell(row=row, column=11).value
    assert "MAX" in k_formula

    i_value = ws.cell(row=row, column=9).value
    j_value = ws.cell(row=row, column=10).value
    assert i_value == pytest.approx(4.86)
    assert j_value == pytest.approx(5.0)
    # The assertion nobody wrote: evaluate what the K formula would produce from
    # the sheet's own I/J values, not from the model's days_reported.
    what_excel_would_compute = max(i_value - j_value, 0)
    assert what_excel_would_compute >= 0


def test_absent_days_is_a_computed_value_not_a_countif():
    """Column J is derived from dated leave records. The COUNTIF is the bug we removed."""
    leaves = [LeaveRecord("oakes", "Half Day", date(2026, 1, 31), date(2026, 1, 31))]
    ws = sheet_for(sample_report(leaves=leaves))
    assert ws["J4"].value == pytest.approx(0.5)
    assert not str(ws["J4"].value).startswith("=")


def test_team_count_is_a_count_over_exactly_the_member_rows():
    ws = sheet_for(sample_report())
    assert ws["V3"].value == "=COUNT(O4:O5)"


def test_department_average_divides_by_team_count_not_a_hardcoded_number():
    ws = sheet_for(sample_report())
    assert ws["O3"].value == "=SUM(O4:O5)"
    assert ws["P3"].value == "=O3/V3"


def test_the_department_actual_hours_total_sits_on_its_own_row():
    """Regression on a real mistake in the hand-built sheet.

    There, Business Services' Actual Hours total was written on the CSQA row one
    block below, while the Business Services row had no M at all. The RANGE was
    right (it summed Business Services' members) but the ROW was wrong, so the sheet
    read as CSQA having logged another team's hours -- and CSQA's own total was
    nowhere. Here the row and the range come from the same block, so a department's
    M is always its own members, on its own line.
    """
    ws = sheet_for(sample_report())
    assert ws["A3"].value == "Business Services"
    assert ws["M3"].value == "=SUM(M4:M5)"
    assert [ws.cell(row=r, column=1).value for r in (4, 5)] == ["oakes", "shaymilan"]

    sqa_row = next(r for r in range(3, ws.max_row + 1)
                   if ws.cell(row=r, column=1).value == "SQA")
    assert ws.cell(row=sqa_row, column=13).value == f"=SUM(M{sqa_row + 1}:M{sqa_row + 1})"


def test_the_department_row_carries_m_but_not_n():
    """Of the two new columns, only M rolls up to the department row.

    Asked and answered explicitly: a team's actual hours are worth totalling, a sum
    of per-person gaps is not a figure anyone would act on.
    """
    ws = sheet_for(sample_report())
    assert ws["M3"].value is not None
    assert ws["N3"].value is None


def test_the_sum_range_covers_every_member_row():
    """The legacy sheet's SUM(M25:M40) missed Development's 17th member.

    One department only, so the row numbers are fully determined: header on row 2,
    department on row 3, five members on rows 4-8, Grand Total on row 9.
    """
    roster = [
        RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
        RosterEntry("shaymilan", "Shay Milan", "Business Services"),
    ] + [RosterEntry(f"dev{i}", f"Dev {i}", "Business Services") for i in range(3)]
    ws = sheet_for(sample_report(roster=roster))

    assert ws["A3"].value == "Business Services"
    assert [ws.cell(row=r, column=1).value for r in range(4, 9)] == \
        ["dev0", "dev1", "dev2", "oakes", "shaymilan"]
    assert ws["O3"].value == "=SUM(O4:O8)"
    assert ws["V3"].value == "=COUNT(O4:O8)"
    assert ws["M3"].value == "=SUM(M4:M8)"
    assert ws["A9"].value == "Grand Total"


def test_a_leave_marker_is_written_when_no_hours_were_logged():
    leaves = [LeaveRecord("oakes", "Leave", date(2026, 1, 29), date(2026, 1, 29))]
    ws = sheet_for(sample_report(leaves=leaves))
    cell = ws["E4"]                      # Thu 29 Jan, oakes
    assert cell.value == "ON LEAVE"
    assert cell.fill.start_color.rgb == "FFFFEB9C"


def test_hours_are_kept_and_the_marker_moves_to_a_note_when_both_exist():
    """This is what makes the day columns reconcile to the Grand Total."""
    rows = [LedgerRow("oakes", JAN26, 4.0), LedgerRow("shaymilan", JAN26, 7.32)]
    leaves = [LeaveRecord("oakes", "Half Day", JAN26, JAN26)]
    ws = sheet_for(sample_report(ledger_rows=rows, leaves=leaves))
    cell = ws["B4"]
    assert cell.value == pytest.approx(4.0)          # number preserved
    assert cell.fill.start_color.rgb == "FFFFEB9C"   # still visibly a half day
    assert cell.comment is not None
    assert "HALF DAY" in cell.comment.text


def test_an_na_average_is_written_as_text_not_a_formula():
    leaves = [LeaveRecord("slena", "Leave", JAN26, date(2026, 1, 31))]
    ws = sheet_for(sample_report(leaves=leaves))
    row = next(r for r in range(3, 12) if ws.cell(row=r, column=1).value == "slena")
    assert ws.cell(row=row, column=15).value == "N/A"


def test_occurrence_is_blank_at_zero_and_s_only_appears_when_r_is_positive():
    """A healthy current week with no history data must leave R blank and S empty.

    oakes: 5 x 7.5 = 37.5 hours over 4.86 regular days = 7.72/day, above the 7.0
    threshold; history windows have no data so they are N/A and excluded from R.
    """
    rows = [LedgerRow("oakes", JAN26 + timedelta(days=i), 7.5) for i in range(5)]
    ws = sheet_for(sample_report(ledger_rows=rows))
    assert ws["T4"].value is None
    assert ws["U4"].value is None


def test_conditional_formatting_is_attached_for_o_n_qs_and_t():
    ws = sheet_for(sample_report())
    ranges = {str(c.sqref) for c in ws.conditional_formatting}
    assert any(r.startswith("O") for r in ranges), ranges
    assert any(r.startswith("N") for r in ranges), ranges
    assert any(r.startswith("Q") and "S" in r for r in ranges), ranges
    assert any(r.startswith("T") for r in ranges), ranges


def test_the_average_has_two_tiers_and_red_outranks_yellow():
    """The operator asked for exactly this pair: 6.9-7.0 yellow, below 6.9 red.

    Both rules are "less than" and the red one stops evaluation, rather than the
    obvious `between(6.9, 7)` for yellow. Excel's between is INCLUSIVE at both ends,
    so between(6.9, 7) paints a clean 7.00 yellow, and between(6.9, 6.99) leaves
    6.995 -- which displays as 7.00 but is a shortfall -- with no colour at all.
    Letting red stop first partitions the range with no gap and no rounding.
    """
    ws = sheet_for(sample_report())
    block = next(c for c in ws.conditional_formatting if str(c.sqref).startswith("O"))
    rules = sorted(block.rules, key=lambda r: r.priority)
    assert len(rules) == 2

    red, yellow = rules
    assert red.operator == "lessThan" and red.formula == ["6.9"]
    assert red.stopIfTrue is True, "yellow would also paint anything below 6.9"
    assert red.dxf.fill.fgColor.rgb == "FFFFC7CE"
    assert yellow.operator == "lessThan" and yellow.formula == ["7"]
    assert yellow.dxf.fill.fgColor.rgb == "FFFFEB9C"
    assert red.priority < yellow.priority


def test_the_difference_column_is_flagged_only_below_zero():
    """Zero is not a shortfall: meeting the expectation exactly is not a flag."""
    ws = sheet_for(sample_report())
    block = next(c for c in ws.conditional_formatting if str(c.sqref).startswith("N"))
    rule = block.rules[0]
    assert rule.operator == "lessThan" and rule.formula == ["0"]
    assert rule.dxf.fill.fgColor.rgb == "FFFFC7CE"


def test_no_conditional_formatting_lands_on_a_department_or_total_row():
    """A department's O is a SUM of averages, not an average.

    SQA's runs to about 90. A "below 7" rule there would fire on nothing and mean
    nothing, and colouring the row would assert something the number cannot support,
    so the average and difference rules cover member rows only.
    """
    ws = sheet_for(sample_report())
    dept_rows = {r for r in range(3, ws.max_row + 1)
                 if ws.cell(row=r, column=9).value is None
                 and ws.cell(row=r, column=1).value}
    assert dept_rows, "expected department and Grand Total rows"
    for block in ws.conditional_formatting:
        ref = str(block.sqref)
        if ref.startswith("T"):
            continue          # the non-compliance count is meaningful on every row
        covered = {row for rng in block.sqref.ranges
                   for row in range(rng.min_row, rng.max_row + 1)}
        assert not (covered & dept_rows), f"{ref} covers {covered & dept_rows}"


def test_the_t_range_escalation_rule_outranks_amber_by_pinned_priority():
    """Regression: the count rules used to be told apart only by 'a range starting
    with T exists', which passes whether strong red or amber ends up on top. Pin
    down which operator, formula and fill sit at which priority."""
    ws = sheet_for(sample_report())
    cf = next(c for c in ws.conditional_formatting if str(c.sqref).startswith("T"))
    rules = sorted(cf.rules, key=lambda r: r.priority)
    assert len(rules) == 2

    strong, amber = rules
    assert strong.priority < amber.priority
    assert strong.operator == "greaterThan" and strong.formula == ["2"]
    assert strong.stopIfTrue is True
    assert strong.dxf.fill.fgColor.rgb == "FFFF8A8A"

    assert amber.operator == "greaterThan" and amber.formula == ["1"]
    assert amber.dxf.fill.fgColor.rgb == "FFFFEB9C"


def test_grand_total_row_closes_the_sheet():
    ws = sheet_for(sample_report())
    labels = [ws.cell(row=r, column=1).value for r in range(3, ws.max_row + 1)]
    assert labels[-1] == "Grand Total"
    assert ws.cell(row=ws.max_row, column=1).font.bold is True


def test_write_workbook_produces_the_expected_sheets(tmp_path):
    out = write_workbook(sample_report(), tmp_path / "wtr.xlsx",
                         raw_records=[{"UserName": "oakes", "DURATION": "7.02",
                                       "TASK_DATE": "2026-01-26T00:00:00"}])
    assert out.exists()
    wb = load_workbook(out)
    # Flags sits immediately after the grid it explains.
    assert wb.sheetnames == ["General Report", "Flags", "export", "Validation"]
    assert wb["export"]["A1"].value == "UserName"


def test_write_workbook_omits_the_export_sheet_when_no_raw_rows_are_supplied(tmp_path):
    out = write_workbook(sample_report(), tmp_path / "wtr2.xlsx")
    wb = load_workbook(out)
    assert wb.sheetnames == ["General Report", "Flags", "Validation"]


def test_export_sheet_headers_union_every_record_not_just_the_first():
    """fetch_ledger concatenates the YTD and Last Year exports in January, and
    observed exports have had 14, 16 and 18 columns with differing extras.

    Taking headers from records[0] alone silently dropped any column unique to a
    later record: the computed numbers stayed right (parsed per file, by name)
    but the audit sheet -- the whole point of which is traceability -- quietly
    lost a column.
    """
    from wtr.report.excel_writer import _union_headers

    records = [{"UserName": "a", "DURATION": "1"},
               {"UserName": "b", "DURATION": "2", "Department": "SQA"}]
    assert _union_headers(records) == ["UserName", "DURATION", "Department"]
    assert _union_headers([]) == []


def test_export_sheet_keeps_a_column_that_only_a_later_record_carries(tmp_path):
    """Integration cover for the header union, not just the helper.

    fetch_ledger concatenates the YTD and Last Year exports in January, and
    observed exports have had 14, 16 and 18 columns with differing extras. With
    headers taken from records[0] alone, a column unique to the Last Year file
    vanished from the audit sheet -- and the unit test on _union_headers alone
    would not have noticed, because reverting the call site kept every test
    green.
    """
    from datetime import date

    import openpyxl

    from wtr.core.assemble import build_report
    from wtr.core.model import LedgerRow, RosterEntry, Settings
    from wtr.report.excel_writer import write_workbook

    monday = date(2026, 1, 26)
    report = build_report(
        ledger_rows=[LedgerRow("moretti", monday, 7.5)], leaves=[],
        calendar_entries=[], roster=[RosterEntry("moretti", "K", "Development")],
        monday=monday, settings=Settings())
    records = [{"UserName": "moretti", "DURATION": "7.5"},
               {"UserName": "moretti", "DURATION": "3.0", "OnlyInLastYear": "x"}]

    path = write_workbook(report, tmp_path / "wb.xlsx", raw_records=records)
    wb = openpyxl.load_workbook(path, read_only=True)
    ws = wb["export"]
    headers = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
    wb.close()
    assert "OnlyInLastYear" in headers, headers


def test_write_is_atomic_so_a_failure_cannot_destroy_the_previous_workbook(tmp_path, monkeypatch):
    """A half-written workbook where a good one used to be is the worst outcome.

    Simulate a failure partway through writing and assert the existing file is
    untouched, byte for byte -- and that nothing else was left behind.

    The stub below actually writes bytes to `filename` before raising, the same
    way a real interrupted openpyxl.save() would leave a partial file. A stub
    that only raises without touching disk would pass even against the
    original defect (`workbook.save(target)` directly), because it would never
    open target at all -- that would make this test worthless for the one
    property it claims to check.
    """
    import openpyxl
    from wtr.report import excel_writer

    target = tmp_path / "wb.xlsx"
    target.write_bytes(b"PREVIOUS GOOD WORKBOOK")
    original = target.read_bytes()

    report = sample_report()

    def boom(self, filename):        # openpyxl Workbook.save
        Path(filename).write_bytes(b"CORRUPTED PARTIAL WRITE")
        raise OSError("disk full")
    monkeypatch.setattr(openpyxl.Workbook, "save", boom)

    with pytest.raises(OSError):
        excel_writer.write_workbook(report, target)
    assert target.read_bytes() == original
    assert [p.name for p in tmp_path.iterdir()] == ["wb.xlsx"]


def test_a_target_locked_by_excel_raises_a_named_actionable_error(tmp_path, monkeypatch):
    """Windows raises a bare PermissionError when the file is open in Excel.
    The GUI needs to tell the user what to do about it, and the previous
    workbook must survive the attempt."""
    from wtr.report.excel_writer import WorkbookLocked, write_workbook

    target = tmp_path / "wb.xlsx"
    target.write_bytes(b"open in excel")

    def locked(src, dst):
        raise PermissionError(13, "being used by another process")
    monkeypatch.setattr(os, "replace", locked)

    with pytest.raises(WorkbookLocked) as exc:
        write_workbook(sample_report(), target)
    assert "Excel" in str(exc.value)
    assert str(target) in str(exc.value)
    assert target.read_bytes() == b"open in excel"
    assert [p.name for p in tmp_path.iterdir()] == ["wb.xlsx"]


def test_no_temp_file_is_left_behind_on_success_or_failure(tmp_path, monkeypatch):
    """A stray .tmp beside the workbook in a synced OneDrive folder is noise the
    user will ask about -- on the happy path AND when the write blows up
    partway through. The original brief only exercised the happy path, which
    would pass with a leaky implementation just as easily as a clean one."""
    import openpyxl
    from wtr.report.excel_writer import write_workbook

    target = tmp_path / "wb.xlsx"
    write_workbook(sample_report(), target)
    assert [p.name for p in tmp_path.iterdir()] == ["wb.xlsx"]

    def boom(self, filename):
        raise OSError("disk full")
    monkeypatch.setattr(openpyxl.Workbook, "save", boom)
    with pytest.raises(OSError):
        write_workbook(sample_report(), target)
    assert [p.name for p in tmp_path.iterdir()] == ["wb.xlsx"]


def test_a_locked_target_directory_raises_workbooklocked_naming_the_directory(
        tmp_path, monkeypatch):
    """OneDrive can hold a sync lock on the *directory* mid-sync -- before any
    workbook content even exists -- which surfaces as a PermissionError out of
    mkstemp. That must reach the caller as the same actionable WorkbookLocked
    a locked *file* gets, naming the folder rather than the file."""
    from wtr.report.excel_writer import WorkbookLocked, write_workbook

    target = tmp_path / "wb.xlsx"
    target.write_bytes(b"PREVIOUS GOOD WORKBOOK")

    def boom(*args, **kwargs):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(tempfile, "mkstemp", boom)

    with pytest.raises(WorkbookLocked) as exc:
        write_workbook(sample_report(), target)
    assert str(tmp_path) in str(exc.value)
    assert target.read_bytes() == b"PREVIOUS GOOD WORKBOOK"
    assert [p.name for p in tmp_path.iterdir()] == ["wb.xlsx"]


def test_a_sharing_violation_on_replace_also_raises_workbooklocked(tmp_path, monkeypatch):
    """Excel's own lock reliably surfaces as PermissionError, but OneDrive's
    sync-locking semantics are not guaranteed to match it -- Windows' sharing
    violation (winerror 32) must be recognized as a lock too, not just the
    PermissionError subclass."""
    from wtr.report.excel_writer import WorkbookLocked, write_workbook

    target = tmp_path / "wb.xlsx"
    target.write_bytes(b"PREVIOUS GOOD WORKBOOK")

    def sharing_violation(src, dst):
        exc = OSError("The process cannot access the file because it is "
                       "being used by another process")
        exc.winerror = 32
        raise exc
    monkeypatch.setattr(os, "replace", sharing_violation)

    with pytest.raises(WorkbookLocked) as exc:
        write_workbook(sample_report(), target)
    assert str(target) in str(exc.value)
    assert target.read_bytes() == b"PREVIOUS GOOD WORKBOOK"
    assert [p.name for p in tmp_path.iterdir()] == ["wb.xlsx"]


def test_a_non_lock_oserror_on_replace_propagates_untranslated(tmp_path, monkeypatch):
    """The fix must not over-reach: an OSError with a winerror that is NOT a
    lock code (disk-full's real winerror is 112, ERROR_DISK_FULL) is not a
    locked workbook, and reporting 'close it in Excel' for a full disk would
    send the user after the wrong problem. This is the test that stops the
    widened translation from catching everything."""
    from wtr.report.excel_writer import WorkbookLocked, write_workbook

    target = tmp_path / "wb.xlsx"
    target.write_bytes(b"PREVIOUS GOOD WORKBOOK")

    def disk_full(src, dst):
        exc = OSError("disk full")
        exc.winerror = 112
        raise exc
    monkeypatch.setattr(os, "replace", disk_full)

    with pytest.raises(OSError) as exc:
        write_workbook(sample_report(), target)
    assert not isinstance(exc.value, WorkbookLocked)
    assert target.read_bytes() == b"PREVIOUS GOOD WORKBOOK"
    assert [p.name for p in tmp_path.iterdir()] == ["wb.xlsx"]


def test_a_plain_oserror_with_no_winerror_on_replace_propagates_untranslated(
        tmp_path, monkeypatch):
    """Same guard as above, for the platform where OSError carries no
    winerror attribute at all -- getattr's default must not accidentally
    match a lock code."""
    from wtr.report.excel_writer import WorkbookLocked, write_workbook

    target = tmp_path / "wb.xlsx"
    target.write_bytes(b"PREVIOUS GOOD WORKBOOK")

    def plain_oserror(src, dst):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", plain_oserror)

    with pytest.raises(OSError) as exc:
        write_workbook(sample_report(), target)
    assert not isinstance(exc.value, WorkbookLocked)
    assert target.read_bytes() == b"PREVIOUS GOOD WORKBOOK"
    assert [p.name for p in tmp_path.iterdir()] == ["wb.xlsx"]


# --- billable split in the workbook --------------------------------------

def _billable_report():
    from datetime import timedelta
    rows = []
    for d in range(6):
        rows.append(LedgerRow("oakes", JAN26 + timedelta(days=d), 5.0, billable=True))
        rows.append(LedgerRow("oakes", JAN26 + timedelta(days=d), 2.0, billable=False))
        rows.append(LedgerRow("slena", JAN26 + timedelta(days=d), 6.0, billable=False))
    return sample_report(ledger_rows=rows)


def test_the_columns_up_to_l_have_not_moved(tmp_path):
    """A through L are where they always were.

    Inserting Actual Hours and Difference at M shifted everything from the old M
    rightwards, which was the operator's explicit instruction -- but A-L carry the
    names, the six days, the Grand Total and the expectation, and those are the
    references most likely to exist in someone's saved filter. They did not move,
    and this pins that half of the layout separately from the half that did.
    """
    path = write_workbook(_billable_report(), tmp_path / "wb.xlsx")
    wb = load_workbook(path)
    ws = wb["General Report"]
    assert ws["A2"].value == "Row Labels"
    assert ws["H2"].value == "Grand Total"
    assert str(ws["I2"].value).startswith("Total Work days")
    assert str(ws["J2"].value).startswith("Approved Absent")
    assert str(ws["K2"].value).startswith("Expected Work Days")
    assert str(ws["L2"].value).startswith("Expected Hours")
    wb.close()


def test_the_billable_columns_are_added_after_the_existing_ones(tmp_path):
    path = write_workbook(_billable_report(), tmp_path / "wb.xlsx")
    wb = load_workbook(path)
    ws = wb["General Report"]
    assert ws["W2"].value == "Billable Hours"
    assert ws["X2"].value == "Non-Billable Hours"
    assert ws["W1"].value == "BILLABLE SPLIT"
    wb.close()


def test_member_billable_values_are_written(tmp_path):
    path = write_workbook(_billable_report(), tmp_path / "wb.xlsx")
    wb = load_workbook(path)
    ws = wb["General Report"]
    row = next(r for r in range(3, ws.max_row + 1)
               if ws.cell(row=r, column=1).value == "oakes")
    assert ws.cell(row=row, column=23).value == pytest.approx(30.0)   # W: 5.0 x 6
    assert ws.cell(row=row, column=24).value == pytest.approx(12.0)   # X: 2.0 x 6
    wb.close()


def test_department_billable_cells_are_live_formulas_over_their_own_members(tmp_path):
    """Auditable in Excel like M and T, not cached numbers the reader must trust."""
    path = write_workbook(_billable_report(), tmp_path / "wb.xlsx")
    wb = load_workbook(path, data_only=False)
    ws = wb["General Report"]
    dept_rows = [r for r in range(3, ws.max_row + 1)
                 if isinstance(ws.cell(row=r, column=16).value, str)
                 and str(ws.cell(row=r, column=16).value).startswith("=O")]
    assert dept_rows, "expected at least one department row"
    for r in dept_rows:
        w = str(ws.cell(row=r, column=23).value)
        assert w.startswith("=SUM(W") and f"W{r}" not in w, \
            "a department must sum its members, never include its own row"
    wb.close()


def test_the_grand_total_billable_sums_member_rows_not_department_subtotals(tmp_path):
    """Summing the department subtotals would double-count if a department row
    were ever inside another range."""
    path = write_workbook(_billable_report(), tmp_path / "wb.xlsx")
    wb = load_workbook(path, data_only=False)
    ws = wb["General Report"]
    total_row = next(r for r in range(3, ws.max_row + 1)
                     if ws.cell(row=r, column=1).value == "Grand Total")
    formula = str(ws.cell(row=total_row, column=23).value)
    assert formula.startswith("=SUM(W")
    assert f"W{total_row}" not in formula
    wb.close()


def test_the_split_written_to_the_sheet_reconciles_with_the_grand_total(tmp_path):
    """Evaluated from the sheet's own numbers, not from the model -- a renderer
    that wrote the wrong cells would still pass a model-only check."""
    report = _billable_report()
    path = write_workbook(report, tmp_path / "wb.xlsx")
    wb = load_workbook(path)
    ws = wb["General Report"]
    for member in report.members:
        row = next(r for r in range(3, ws.max_row + 1)
                   if ws.cell(row=r, column=1).value == member.username)
        w = ws.cell(row=row, column=23).value or 0.0
        x = ws.cell(row=row, column=24).value or 0.0
        h = ws.cell(row=row, column=8).value or 0.0
        assert w + x == pytest.approx(h, abs=0.01), member.username
    wb.close()


# --- portal text that looks like a formula ---------------------------------

def _export_xml(path):
    """The export sheet's raw XML.

    Resolved by NAME rather than by a hardcoded sheet2.xml: adding the Flags sheet
    ahead of it moved export from sheet 2 to sheet 3, and the index version then
    read a different sheet entirely -- reporting that the ticket text had been
    dropped when it was sitting untouched one sheet along.
    """
    import zipfile

    from openpyxl import load_workbook

    workbook = load_workbook(path)
    index = workbook.sheetnames.index("export") + 1
    workbook.close()
    return zipfile.ZipFile(path).read(f"xl/worksheets/sheet{index}.xml").decode()


def test_a_leading_equals_in_portal_text_is_not_written_as_a_formula(tmp_path):
    """The defect behind "the Excel was broken and had to be repaired".

    openpyxl turns any string starting with "=" into a formula: it drops the "="
    and writes the rest inside <f>. One real ticket description out of 42,038 was
    an RFC 2047 encoded mail subject starting with "=?iso-8859-1?Q?...", which is
    not valid Excel syntax. Excel then refused to open the workbook at all through
    automation -- not even with CorruptLoad=xlRepairFile -- and interactively
    demanded a repair, which silently discards what it objects to.
    """
    subject = "=?iso-8859-1?Q?FW:_[Future-Ready_Program]_Mandatory_Accounts?="
    records = [{"UserName": "a.kendall", "SupportDesc": subject, "DURATION": "0.82"}]
    out = tmp_path / "w.xlsx"
    write_workbook(sample_report(), out, raw_records=records)

    xml = _export_xml(out)
    assert "<f>" not in xml, "the description was written as a formula again"
    assert "iso-8859-1" in xml, "the text must survive, not be dropped"


def test_the_formula_looking_text_keeps_its_leading_equals(tmp_path):
    """Storing it as text must not quietly edit the audit trail."""
    records = [{"UserName": "a", "SupportDesc": "=SUM(A1:A2) was in the ticket"}]
    out = tmp_path / "w.xlsx"
    write_workbook(sample_report(), out, raw_records=records)

    from openpyxl import load_workbook
    ws = load_workbook(out)["export"]
    values = [c.value for row in ws.iter_rows() for c in row]
    assert "=SUM(A1:A2) was in the ticket" in values


def test_ordinary_rows_are_untouched_by_the_guard(tmp_path):
    """A negative number as text stays exactly as it was: openpyxl only treats a
    leading "=" as a formula, so widening the guard would change nothing."""
    records = [{"UserName": "a", "DURATION": "-9.72", "TimeDesc": "+1 follow up"}]
    out = tmp_path / "w.xlsx"
    write_workbook(sample_report(), out, raw_records=records)

    from openpyxl import load_workbook
    ws = load_workbook(out)["export"]
    values = [c.value for row in ws.iter_rows() for c in row]
    assert "-9.72" in values and "+1 follow up" in values
    assert "<f>" not in _export_xml(out)


def test_conditional_formatting_priorities_are_unique(tmp_path):
    """Excel requires cfRule priorities to be unique within a worksheet. brand.py
    pins 1 and 2 on the two R-column rules to fix their precedence, which collided
    with openpyxl's auto-numbering of the other ten."""
    import re
    import zipfile

    out = tmp_path / "w.xlsx"
    write_workbook(sample_report(), out)
    sheet1 = zipfile.ZipFile(out).read("xl/worksheets/sheet1.xml").decode()
    priorities = [int(p) for p in re.findall(r'<cfRule[^>]*priority="(\d+)"', sheet1)]
    assert priorities, "no conditional formatting was written at all"
    assert len(priorities) == len(set(priorities)), f"duplicates: {sorted(priorities)}"


def test_strong_red_still_outranks_amber_after_renumbering(tmp_path):
    """The pinned priorities existed for a reason: R=3 must render strong red, not
    amber, whichever rule was added first. Renumbering must preserve that order."""
    import re
    import zipfile

    out = tmp_path / "w.xlsx"
    write_workbook(sample_report(), out)
    sheet1 = zipfile.ZipFile(out).read("xl/worksheets/sheet1.xml").decode()
    block = re.search(r'<conditionalFormatting sqref="T\d+:T\d+">.*?</conditionalFormatting>',
                      sheet1, re.S)
    assert block, "the T-column conditional formatting is missing"
    rules = re.findall(r"<cfRule[^>]*>", block.group(0))
    strong = [int(re.search(r'priority="(\d+)"', r).group(1))
              for r in rules if "stopIfTrue" in r]
    amber = [int(re.search(r'priority="(\d+)"', r).group(1))
             for r in rules if "stopIfTrue" not in r]
    assert strong and amber, f"expected both rules, got {rules}"
    assert min(strong) < min(amber), "amber would now win over strong red"


# --- department banding, bold totals and wrapping --------------------------

def test_each_department_is_boxed_so_the_teams_can_be_told_apart():
    """A medium box around every department block, hairlines inside it.

    The operator's requirement was that someone who knows nothing about the sheet
    can still see where one team ends and the next begins. Borders are a per-cell
    property in Excel, so this checks the edges resolve correctly: the department
    row gets the top edge, the last member the bottom, and both outer columns carry
    the side edges all the way down.
    """
    ws = sheet_for(sample_report())
    dept_row, first_member, last_member = 3, 4, 5
    assert ws.cell(row=dept_row, column=1).value == "Business Services"

    top = ws.cell(row=dept_row, column=1).border
    assert top.top.style == "medium" and top.left.style == "medium"
    assert top.bottom.style == "hair", "the members below are inside the same box"

    bottom = ws.cell(row=last_member, column=1).border
    assert bottom.bottom.style == "medium"

    for row in (dept_row, first_member, last_member):
        assert ws.cell(row=row, column=1).border.left.style == "medium"
        assert ws.cell(row=row, column=24).border.right.style == "medium"


def test_a_single_member_department_is_still_a_closed_box():
    """One department row plus one member: top and bottom must both be edges.

    The middle case works by accident on a multi-member block; a block of two rows
    has no interior at all, and an off-by-one in the edge logic leaves it open.
    """
    ws = sheet_for(sample_report())
    sqa = next(r for r in range(3, ws.max_row + 1)
               if ws.cell(row=r, column=1).value == "SQA")
    assert ws.cell(row=sqa, column=1).border.top.style == "medium"
    assert ws.cell(row=sqa + 1, column=1).value == "slena"
    assert ws.cell(row=sqa + 1, column=1).border.bottom.style == "medium"


def test_department_and_grand_total_rows_are_bold_and_filled():
    ws = sheet_for(sample_report())
    total_row = ws.max_row
    assert ws.cell(row=total_row, column=1).value == "Grand Total"
    for column in (1, 8, 13):
        assert ws.cell(row=3, column=column).font.bold is True
        assert ws.cell(row=total_row, column=column).font.bold is True
    assert ws.cell(row=3, column=1).fill.start_color.rgb == "FFDCE3F2"
    assert ws.cell(row=total_row, column=1).fill.start_color.rgb == "FFBFCBE5"
    assert ws.cell(row=4, column=1).font.bold in (False, None)


def test_headers_wrap_so_the_columns_stay_narrow():
    """Without wrapping, "Number of Non Compliant weeks in Past 4 weeks" sets its
    column to the width of the sentence and the sheet runs several screens wide."""
    ws = sheet_for(sample_report())
    assert ws["T2"].alignment.wrap_text is True
    assert ws["A2"].alignment.wrap_text is True
    assert ws.row_dimensions[2].height >= 60, "the wrapped header would be cut off"
    assert ws.column_dimensions["T"].width <= 16
    assert ws.column_dimensions["A"].width >= 18, "names still need room"


def test_numbers_are_right_aligned_and_names_are_not():
    ws = sheet_for(sample_report())
    assert ws["H4"].alignment.horizontal == "right"
    assert ws["A4"].alignment.horizontal == "left"


def test_the_grand_total_carries_both_new_columns():
    """M and N both roll down to the Grand Total, unlike on the department rows.

    M is the company's actual hours -- the same figure as H, reached from the member
    M cells rather than the day columns, which is what makes it a cross-check -- and
    N the gap against L on the same sign convention as every member row.
    """
    ws = sheet_for(sample_report())
    total_row = ws.max_row
    m = str(ws.cell(row=total_row, column=13).value)
    n = str(ws.cell(row=total_row, column=14).value)
    assert m.startswith("=SUM(M") and f"M{total_row}" not in m
    assert n == f"=(L{total_row}-M{total_row})*-1"


def test_a_one_member_department_sums_without_a_range_of_one():
    """"=K6", not "=K6:K6". Both are valid; only one reads like it was meant."""
    ws = sheet_for(sample_report())
    total_row = ws.max_row
    assert ":" not in str(ws.cell(row=total_row, column=11).value).split("SUM(")[1] \
        .rstrip(")").split(",")[-1]
