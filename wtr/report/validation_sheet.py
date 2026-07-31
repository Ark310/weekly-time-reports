"""The audit trail sheet: what produced this workbook, and what we noticed.

Any sheet can be traced back to the settings, calendar and data that made it. If a
number here is surprising, this tab says why.
"""
from __future__ import annotations

from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from wtr.core.model import WeeklyReport
from wtr.report import brand

SHEET_NAME = "Validation"


def _section(ws: Worksheet, row: int, title: str) -> int:
    cell = ws.cell(row=row, column=1, value=title)
    cell.font = brand.BOLD
    return row + 1


def write_validation_sheet(workbook: Workbook, report: WeeklyReport) -> Worksheet:
    ws = workbook.create_sheet(SHEET_NAME)
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 70

    row = _section(ws, 1, "Report window")
    ws.cell(row=row, column=1, value="From")
    ws.cell(row=row, column=2, value=report.window[0].isoformat())
    row += 1
    ws.cell(row=row, column=1, value="To")
    ws.cell(row=row, column=2, value=report.window[-1].isoformat())
    row += 1
    ws.cell(row=row, column=1, value="Comparison weeks")
    ws.cell(row=row, column=2, value=", ".join(report.prior_week_labels) or "none")
    row += 2

    settings = report.settings_used
    row = _section(ws, row, "Settings used")
    if settings is not None:
        pairs = [
            ("Regular days baseline", settings.regular_days_baseline),
            ("Standard hours per day", settings.standard_hours),
            ("Half day weight", settings.half_day_weight),
            ("Red threshold", settings.red_threshold),
            ("Holiday locations", ", ".join(sorted(settings.holiday_locations))),
            ("Team Count basis", "members with a numeric average"),
        ]
        for name, value in pairs:
            ws.cell(row=row, column=1, value=name)
            ws.cell(row=row, column=2, value=value)
            row += 1
    else:
        ws.cell(row=row, column=1, value="not recorded")
        row += 1
    row += 1

    row = _section(ws, row, "Calendar applied")
    applied = [(e, "Holiday") for e in report.holidays_applied] + \
              [(e, "Working Day") for e in report.working_days_applied]
    if not applied:
        ws.cell(row=row, column=1, value="none — baseline Regular Days used unchanged")
        row += 1
    else:
        for entry, kind in applied:
            ws.cell(row=row, column=1, value=kind)
            ws.cell(row=row, column=2, value=entry.day.isoformat())
            ws.cell(row=row, column=3, value=f"{entry.name} ({entry.location})")
            row += 1
    row += 1

    row = _section(ws, row, "Calendar entries ignored")
    ignored = [d for d in report.deviations if d.kind == "calendar_entry_ignored"]
    if not ignored:
        ws.cell(row=row, column=1,
                value="none — every in-window calendar entry matched a recognised type and location")
        row += 1
    else:
        for dev in ignored:
            ws.cell(row=row, column=1, value=dev.subject)
            ws.cell(row=row, column=2, value=dev.detail)
            row += 1
    row += 1

    row = _section(ws, row, "History residual: entire history is N/A")
    all_na = [m.username for m in report.members
              if m.history and all(v is None for v in m.history)]
    if not all_na:
        ws.cell(row=row, column=1,
                value="none — no member's entire prior history (O, P and Q) is N/A")
        row += 1
    else:
        ws.cell(row=row, column=1,
                value="N/A here cannot distinguish 'no data for this week' from "
                      "'employed, present, and logged nothing' — the members below "
                      "have three straight weeks of N/A history")
        row += 1
        for username in all_na:
            ws.cell(row=row, column=1, value=username)
            row += 1
    row += 1

    row = _section(ws, row, "Company-wide figures (before any selection)")
    ws.cell(row=row, column=1, value="Company-wide grand total")
    ws.cell(row=row, column=2, value=round(report.company_wide.get("grand_total", 0.0), 2))
    row += 1
    ws.cell(row=row, column=1, value="Company-wide member count")
    ws.cell(row=row, column=2, value=int(report.company_wide.get("member_count", 0)))
    row += 1
    ws.cell(row=row, column=1, value="Members on this sheet")
    ws.cell(row=row, column=2, value=len(report.members))
    row += 1
    ws.cell(row=row, column=1, value="Sunday hours excluded")
    ws.cell(row=row, column=2, value=round(report.sunday_hours_excluded, 2))
    row += 2

    row = _section(ws, row, "Deviations and notes")
    for header, col in (("Kind", 1), ("Subject", 2), ("Detail", 3)):
        ws.cell(row=row, column=col, value=header).font = brand.BOLD
    row += 1
    if not report.deviations:
        ws.cell(row=row, column=1, value="none")
    else:
        for dev in report.deviations:
            ws.cell(row=row, column=1, value=dev.kind)
            ws.cell(row=row, column=2, value=dev.subject)
            ws.cell(row=row, column=3, value=dev.detail)
            row += 1
    return ws
