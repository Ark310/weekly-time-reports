from __future__ import annotations

from datetime import date

from openpyxl import Workbook

from wtr.core.assemble import build_report
from wtr.core.model import CalendarEntry, LedgerRow, RosterEntry, Settings, WeeklyReport
from wtr.report.validation_sheet import write_validation_sheet

JAN26 = date(2026, 1, 26)
ROSTER = [RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
          RosterEntry("shaymilan", "Shay Milan", "Business Services")]


def build(**kw):
    defaults = dict(ledger_rows=[LedgerRow("oakes", JAN26, 7.0)], leaves=[],
                    calendar_entries=[], roster=ROSTER, monday=JAN26,
                    settings=Settings())
    defaults.update(kw)
    return build_report(**defaults)


def sheet_of(report):
    wb = Workbook()
    wb.remove(wb.active)
    return write_validation_sheet(wb, report)


def find_section_header_row(ws, title: str) -> int:
    """Find the row number of a section header by title."""
    for row in ws.iter_rows():
        if row[0].value == title:
            return row[0].row
    raise ValueError(f"Section header '{title}' not found")


def text_of(report) -> str:
    wb = Workbook()
    wb.remove(wb.active)
    ws = write_validation_sheet(wb, report)
    return "\n".join(
        " | ".join("" if c.value is None else str(c.value) for c in row)
        for row in ws.iter_rows()
    )


def test_the_settings_that_produced_the_sheet_are_recorded():
    ws = sheet_of(build())
    settings_row = find_section_header_row(ws, "Settings used")

    # Verify baseline is recorded in column 1 label, column 2 value
    baseline_row = settings_row + 1
    assert ws.cell(row=baseline_row, column=1).value == "Regular days baseline"
    assert ws.cell(row=baseline_row, column=2).value == 4.86

    # Verify standard hours
    standard_row = baseline_row + 1
    assert ws.cell(row=standard_row, column=1).value == "Standard hours per day"
    assert ws.cell(row=standard_row, column=2).value == 7.0

    # Verify Team Count basis
    team_count_row = baseline_row + 5
    assert ws.cell(row=team_count_row, column=1).value == "Team Count basis"
    assert ws.cell(row=team_count_row, column=2).value == "members with a numeric average"

    # Also verify values exist in the flattened text (backwards compatibility)
    body = text_of(build())
    for expected in ("Regular days baseline", "4.86", "Standard hours per day", "7",
                     "Half day weight", "0.5", "Red threshold",
                     "Holiday locations", "Offshore", "Karachi",
                     "Team Count basis"):
        assert expected in body


def test_holidays_applied_are_listed_by_name_and_date():
    feb2 = date(2026, 2, 2)
    entry = CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "Offshore")
    ws = sheet_of(build(monday=feb2, calendar_entries=[entry],
                        ledger_rows=[LedgerRow("oakes", feb2, 7.0)]))

    calendar_row = find_section_header_row(ws, "Calendar applied")
    # First entry is right after the header
    first_entry_row = calendar_row + 1
    assert ws.cell(row=first_entry_row, column=1).value == "Holiday"
    assert ws.cell(row=first_entry_row, column=2).value == "2026-02-05"
    assert "Kashmir Day" in str(ws.cell(row=first_entry_row, column=3).value)


def test_no_holidays_still_produces_an_explicit_line():
    ws = sheet_of(build())
    calendar_row = find_section_header_row(ws, "Calendar applied")
    # First content row after header
    content_row = calendar_row + 1
    assert ws.cell(row=content_row, column=1).value == "none — baseline Regular Days used unchanged"


def test_deviations_are_listed_with_kind_subject_and_detail():
    ws = sheet_of(build(ledger_rows=[LedgerRow("oakes", JAN26, 7.0),
                                     LedgerRow("nolan", JAN26, 6.0)]))

    deviations_row = find_section_header_row(ws, "Deviations and notes")
    # Headers are right after the section title
    header_row = deviations_row + 1
    assert ws.cell(row=header_row, column=1).value == "Kind"
    assert ws.cell(row=header_row, column=2).value == "Subject"
    assert ws.cell(row=header_row, column=3).value == "Detail"

    # First deviation is after headers
    deviation_row = header_row + 1
    assert ws.cell(row=deviation_row, column=1).value == "unknown_ledger_user"
    assert ws.cell(row=deviation_row, column=2).value == "nolan"
    # Detail should be populated but we just verify it exists
    assert ws.cell(row=deviation_row, column=3).value is not None


def test_company_wide_figures_are_recorded_for_a_filtered_run():
    ws = sheet_of(build(ledger_rows=[LedgerRow("oakes", JAN26, 7.0),
                                     LedgerRow("shaymilan", JAN26, 21.0)],
                        selected={"oakes"}))

    company_row = find_section_header_row(ws, "Company-wide figures (before any selection)")
    # First figure is grand total
    total_row = company_row + 1
    assert ws.cell(row=total_row, column=1).value == "Company-wide grand total"
    assert ws.cell(row=total_row, column=2).value == 28.0


def test_the_report_window_dates_appear():
    ws = sheet_of(build())
    window_row = find_section_header_row(ws, "Report window")

    # From date
    from_row = window_row + 1
    assert ws.cell(row=from_row, column=1).value == "From"
    assert ws.cell(row=from_row, column=2).value == "2026-01-26"

    # To date
    to_row = from_row + 1
    assert ws.cell(row=to_row, column=1).value == "To"
    assert ws.cell(row=to_row, column=2).value == "2026-01-31"


def test_calendar_entries_ignored_section_has_an_explicit_empty_case():
    ws = sheet_of(build())
    row = find_section_header_row(ws, "Calendar entries ignored")
    content_row = row + 1
    assert "none" in str(ws.cell(row=content_row, column=1).value)


def test_calendar_entries_ignored_are_listed_when_present():
    feb2 = date(2026, 2, 2)
    entry = CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "OFFSHORE")
    ws = sheet_of(build(monday=feb2, calendar_entries=[entry],
                        ledger_rows=[LedgerRow("oakes", feb2, 7.0)]))

    row = find_section_header_row(ws, "Calendar entries ignored")
    content_row = row + 1
    assert ws.cell(row=content_row, column=1).value == "Kashmir Day"
    assert "OFFSHORE" in str(ws.cell(row=content_row, column=2).value)


def test_history_residual_lists_members_whose_entire_history_is_na():
    """build()'s default oakes row has no prior_ledger_rows, so all three
    prior windows have no evidence for oakes — history is [None, None, None]."""
    ws = sheet_of(build())
    row = find_section_header_row(ws, "History residual: entire history is N/A")
    listed = [ws.cell(row=r, column=1).value for r in range(row + 2, row + 6)]
    assert "oakes" in listed


def test_history_residual_section_is_explicit_when_nobody_qualifies():
    """Both ROSTER members need history data — a member left uncovered would
    still show O=P=Q=N/A and wrongly qualify for the residual list."""
    prior_weeks = (date(2026, 1, 19), date(2026, 1, 12), date(2026, 1, 5))
    prior = [LedgerRow(user, d, 7.0) for user in ("oakes", "shaymilan") for d in prior_weeks]
    ws = sheet_of(build(prior_ledger_rows=[LedgerRow("oakes", JAN26, 7.0)] + prior))
    row = find_section_header_row(ws, "History residual: entire history is N/A")
    assert ws.cell(row=row + 1, column=1).value == \
        "none — no member's entire prior history (O, P and Q) is N/A"


def test_no_deviations_still_produces_an_explicit_line():
    """Empty deviations must say 'none' in column 1, not leave an unlabeled blank."""
    ws = sheet_of(build())
    deviations_row = find_section_header_row(ws, "Deviations and notes")
    # Column headers are in the row after the section header
    header_row = deviations_row + 1
    # "none" appears in the row after the column headers
    content_row = header_row + 1
    assert ws.cell(row=content_row, column=1).value == "none"


def test_settings_not_recorded_is_labelled_explicitly():
    """A None settings block must say so, not leave an unlabeled blank region.

    build_report cannot produce settings_used=None (it dereferences settings
    throughout), so the report is constructed directly — which is exactly why
    WeeklyReport.settings_used is typed Settings | None.
    """
    window = [date(2026, 1, d) for d in range(26, 32)]
    report = WeeklyReport(window=window, departments=[], settings_used=None)
    ws = sheet_of(report)
    settings_row = find_section_header_row(ws, "Settings used")
    assert ws.cell(row=settings_row + 1, column=1).value == "not recorded"
