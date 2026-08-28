"""The Flags sheet: every highlight on the General Report, and what it means.

The grid colours cells and cannot say why. This sheet is the other half of that:
a legend for each rule, then one row per highlighted cell naming the person, the
column, the figure and the condition it tripped.

It is deliberately framed as a list to check rather than a list of failures. On a
measured week, four of five apparent shortfalls were hours entered on the Friday
after the report ran -- the numbers were right and the conclusion would have been
wrong. Anything written here says "look at this", never "this person is short".

The rows come from `wtr.core.report_flags`, which reads the same thresholds the
conditional formatting does, so the sheet and the colours cannot disagree.
"""
from __future__ import annotations

from collections.abc import Sequence

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from wtr.core.model import WeeklyReport
from wtr.core.report_flags import (
    AMBER_WEEKS, AVERAGE_BELOW, AVERAGE_NEAR_MISS, DIFFERENCE_SHORT,
    PRIOR_WEEK_BELOW, RED_WEEKS, REPEAT_NON_COMPLIANCE,
    KIND_NAMES, ReportFlag, flagged_members, flags_for_report, summarise,
)
from wtr.report import brand

SHEET_NAME = "Flags"

COLUMNS: tuple[tuple[str, int], ...] = (
    ("Signal", 34), ("Severity", 11), ("Member", 20), ("Department", 20),
    ("Column", 9), ("Value", 11), ("Why it is highlighted", 78),
)

INTRO = (
    "Every highlighted cell on the General Report, and the rule behind it. Each row "
    "is a prompt to check, not a conclusion: hours entered after this report ran do "
    "not appear in it. On one measured week, four of five apparent shortfalls were "
    "exactly that."
)


def _legend_rows(red_below: float, clean_from: float
                 ) -> list[tuple[str, str, str, str]]:
    """(colour, where, condition, meaning) for each rule the sheet applies.

    Built from the same constants the rules themselves use, so a threshold change
    moves the legend with it. A legend quoting a stale 7.00 while the sheet flagged
    at 6.50 would be worse than no legend.
    """
    return [
        ("Red", "Column O - Average Daily Recorded Hours",
         f"below {red_below:,.2f}",
         KIND_NAMES[AVERAGE_BELOW] + " - below the configured red-flag threshold."),
        ("Amber", "Column O - Average Daily Recorded Hours",
         f"{red_below:,.2f} up to {clean_from:,.2f}",
         KIND_NAMES[AVERAGE_NEAR_MISS] + " - close enough that chasing it would "
         "be noise, far enough that it should not read as clean."),
        ("Red", "Column N - Difference", "below 0.00",
         KIND_NAMES[DIFFERENCE_SHORT] + ". Signed so a surplus is positive and is "
         "never flagged; only a shortfall goes red."),
        ("Red", "Column T - Non-compliant weeks", f"more than {RED_WEEKS}",
         KIND_NAMES[REPEAT_NON_COMPLIANCE] + " - the escalation signal, and the "
         "one worth acting on rather than asking about."),
        ("Amber", "Column T - Non-compliant weeks", f"more than {AMBER_WEEKS}",
         "Two of the past four weeks below the threshold."),
        ("Red", "Columns Q, R, S - the three prior weeks",
         f"below {clean_from:,.2f}",
         KIND_NAMES[PRIOR_WEEK_BELOW] + ". Shown for context beside this week, "
         "not counted again."),
        ("Amber", "The six day columns, B to G", "a leave marker on that date",
         "Not a flag. Approved leave, sickness or a half day, kept alongside any "
         "hours logged that day so the row still adds up to the Grand Total."),
    ]


def _header(ws: Worksheet, row: int, headings: Sequence[str]) -> int:
    for index, text in enumerate(headings, start=1):
        cell = ws.cell(row=row, column=index, value=text)
        cell.font = brand.HEADER_FONT
        cell.fill = brand.HEADER_FILL
        cell.alignment = brand.WRAP_HEADER
    return row + 1


def _title(ws: Worksheet, row: int, text: str) -> int:
    cell = ws.cell(row=row, column=1, value=text)
    cell.font = brand.BOLD
    return row + 1


def _severity_style(cell, severity: str) -> None:
    """Tint a cell in the same pair the grid uses, so the two are recognisable."""
    if severity == "red":
        cell.fill = brand.RED_FILL
        cell.font = brand.RED_FONT
    else:
        cell.fill = brand.AMBER_FILL
        cell.font = brand.AMBER_FONT


def write_flags_sheet(workbook: Workbook, report: WeeklyReport) -> Worksheet:
    """Write the Flags sheet. Written even on a clean week -- see below."""
    ws = workbook.create_sheet(SHEET_NAME)
    for index, (_, width) in enumerate(COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width

    settings = report.settings_used
    red_below = settings.red_threshold if settings is not None else 7.0
    clean_from = settings.standard_hours if settings is not None else 7.0
    flags = flags_for_report(report)

    ws.cell(row=1, column=1, value="FLAGS ON THIS REPORT").font = brand.BOLD
    intro = ws.cell(row=2, column=1, value=INTRO)
    intro.alignment = brand.WRAP_LEFT
    row = 4

    # --- what was found
    row = _title(ws, row, "What was flagged")
    if not flags:
        # A sheet that disappears on a clean week is indistinguishable from a
        # feature that broke, so it is always written and says so in words.
        ws.cell(row=row, column=1,
                value=f"Nothing. No member tripped any rule: red below "
                      f"{red_below:,.2f}, amber under {clean_from:,.2f} h/day.")
        row += 2
    else:
        people = flagged_members(flags)
        ws.cell(row=row, column=1,
                value=f"{len(flags)} highlighted cell(s) across {len(people)} "
                      f"member(s) of {len(report.members)} on this report.")
        row += 1
        for kind, count in summarise(flags):
            ws.cell(row=row, column=1, value=KIND_NAMES.get(kind, kind))
            ws.cell(row=row, column=2, value=count)
            row += 1
        # Said explicitly, because the counts above overlap and their sum looks
        # like a headcount. One member below the threshold is highlighted in both
        # O and N and appears twice.
        ws.cell(row=row, column=1,
                value="These counts overlap: one member can appear under more than "
                      "one signal, so they add up to highlights and not to people.")
        row += 2

    # --- the legend
    row = _title(ws, row, "What each colour means")
    row = _header(ws, row, ("Colour", "Where", "Condition", "Meaning"))
    for colour, where, condition, meaning in _legend_rows(red_below, clean_from):
        _severity_style(ws.cell(row=row, column=1, value=colour),
                        "red" if colour == "Red" else "amber")
        ws.cell(row=row, column=2, value=where)
        ws.cell(row=row, column=3, value=condition)
        detail = ws.cell(row=row, column=4, value=meaning)
        detail.alignment = brand.WRAP_LEFT
        row += 1
    row += 1

    # --- the rows themselves
    row = _title(ws, row, "Every highlighted cell")
    header_row = row
    row = _header(ws, row, [name for name, _ in COLUMNS])
    first_data_row = row
    for flag in flags:
        _write_flag(ws, row, flag)
        row += 1

    if row > first_data_row:
        ws.auto_filter.ref = (f"A{header_row}:"
                              f"{get_column_letter(len(COLUMNS))}{row - 1}")
    else:
        ws.cell(row=row, column=1, value="none")
    ws.freeze_panes = ws.cell(row=first_data_row, column=1)
    return ws


def _write_flag(ws: Worksheet, row: int, flag: ReportFlag) -> None:
    signal = ws.cell(row=row, column=1, value=flag.name)
    _severity_style(signal, flag.severity)
    ws.cell(row=row, column=2, value=flag.severity.title())
    ws.cell(row=row, column=3, value=flag.user)
    ws.cell(row=row, column=4, value=flag.department)
    # A column letter, as text. Left to openpyxl a bare "N" is fine, but keeping
    # every cell here explicit costs nothing and this sheet is read by people
    # cross-referencing letters against the grid.
    ws.cell(row=row, column=5, value=flag.column)
    value = ws.cell(row=row, column=6, value=round(flag.value, 2))
    value.number_format = (brand.DIFFERENCE_FORMAT if flag.column == "N"
                           else brand.HOURS_FORMAT)
    value.alignment = brand.NUMBER_ALIGN
    detail = ws.cell(row=row, column=7, value=flag.detail)
    detail.alignment = brand.WRAP_LEFT
