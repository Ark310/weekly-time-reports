"""Render a WeeklyReport to xlsx.

Columns K, L, M, N and T are emitted as LIVE Excel formulas so the logic is auditable
inside the workbook. Column J is emitted as a value: it is derived from dated leave
records, which is precisely the fix for the COUNTIF that never matched "HALF DAYS".
"""
from __future__ import annotations

import os
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from wtr.core.model import MemberRow, WeeklyReport
from wtr.report import brand
from wtr.report.validation_sheet import write_validation_sheet

SHEET_NAME = "General Report"
NA = "N/A"

HEADERS = (
    "Regular Days", "Absent days", "Days Reported", "Expected Hours",
    "Average Daily Rendered Hours", "Ave Daily Hour per Team",
)
FIRST_DATE_COL = 2      # B
TOTAL_COL = 8           # H
I_COL = 9               # I  Regular Days
J_COL = 10              # J  Absent days
M_COL = 13              # M  Average
N_COL = 14              # N  Ave Daily Hour per Team
O_COL = 15              # O  first history column
R_COL = 18              # R  Occurrence
S_COL = 19              # S  Ave in the past 4 weeks
T_COL = 20              # T  Team Count
U_COL = 21              # U  Billable hours
V_COL = 22              # V  Non-billable hours
# U and V sit AFTER every column the team already reads (A-T). Inserting them
# anywhere earlier would shift Grand Total, Average and Team Count to new
# letters and silently break every saved filter, chart and cell reference
# anyone has built against the historical sheets.
HEADER_ROW = 2
COL_WIDTHS = {"A": 18, "H": 11, "I": 12, "J": 11, "K": 13, "L": 14,
              "M": 15, "N": 15, "O": 15, "P": 15, "Q": 15, "R": 16, "S": 15, "T": 11}


def _write_banner_and_headers(ws: Worksheet, report: WeeklyReport) -> None:
    ws.cell(row=1, column=I_COL, value="TIME OBSERVATION").font = brand.BOLD
    ws.cell(row=1, column=O_COL, value="HOURS IN THE PAST 4 WEEKS").font = brand.BOLD
    ws.cell(row=1, column=U_COL, value="BILLABLE SPLIT").font = brand.BOLD

    label = ws.cell(row=HEADER_ROW, column=1, value="Row Labels")
    label.font = brand.HEADER_FONT
    label.fill = brand.HEADER_FILL

    for offset, day in enumerate(report.window):
        cell = ws.cell(row=HEADER_ROW, column=FIRST_DATE_COL + offset,
                       value=datetime(day.year, day.month, day.day))
        cell.number_format = brand.DATE_FORMAT
        cell.font = brand.HEADER_FONT
        cell.fill = brand.HEADER_FILL

    total = ws.cell(row=HEADER_ROW, column=TOTAL_COL, value="Grand Total")
    total.font = brand.HEADER_FONT
    total.fill = brand.HEADER_FILL

    for offset, text in enumerate(HEADERS):
        ws.cell(row=HEADER_ROW, column=I_COL + offset, value=text).font = brand.BOLD

    for offset in range(3):
        text = report.prior_week_labels[offset] if offset < len(report.prior_week_labels) else ""
        ws.cell(row=HEADER_ROW, column=O_COL + offset, value=text).font = brand.BOLD

    ws.cell(row=HEADER_ROW, column=R_COL,
            value="Occurrence in the past 4 weeks").font = brand.BOLD
    ws.cell(row=HEADER_ROW, column=S_COL,
            value="Ave in the past 4 weeks").font = brand.BOLD
    ws.cell(row=HEADER_ROW, column=T_COL, value="Team Count").font = brand.BOLD
    ws.cell(row=HEADER_ROW, column=U_COL, value="Billable Hours").font = brand.BOLD
    ws.cell(row=HEADER_ROW, column=V_COL, value="Non-Billable Hours").font = brand.BOLD


def _write_member(ws: Worksheet, row: int, member: MemberRow,
                  window: Sequence, standard_hours: float) -> None:
    ws.cell(row=row, column=1, value=member.username)

    for offset, day in enumerate(window):
        col = FIRST_DATE_COL + offset
        hours = member.hours.get(day)
        marker = member.markers.get(day)
        cell = ws.cell(row=row, column=col)

        if hours is not None:
            cell.value = round(hours, 2)
            cell.number_format = brand.HOURS_FORMAT
            if marker:
                # Keep the number, keep the signal: the day columns must still add
                # up to the Grand Total, which the legacy sheet could not manage.
                cell.fill = brand.LEAVE_FILL
                cell.font = brand.LEAVE_FONT
                cell.comment = Comment(f"{marker} recorded on this date", "WTR")
        elif marker:
            cell.value = marker
            cell.fill = brand.LEAVE_FILL
            cell.font = brand.LEAVE_FONT

    ws.cell(row=row, column=TOTAL_COL, value=round(member.grand_total, 2)) \
        .number_format = brand.HOURS_FORMAT
    ws.cell(row=row, column=U_COL, value=round(member.billable_hours, 2))
    ws.cell(row=row, column=V_COL, value=round(member.nonbillable_hours, 2))
    ws.cell(row=row, column=I_COL, value=round(member.regular_days, 2))
    ws.cell(row=row, column=J_COL, value=round(member.absent_days, 2))
    ws.cell(row=row, column=11, value=f"=MAX(I{row}-J{row},0)")             # K
    ws.cell(row=row, column=12, value=f"=K{row}*{_num(standard_hours)}")    # L

    average = ws.cell(row=row, column=M_COL)
    if member.average is None:
        average.value = NA
    else:
        average.value = f"=H{row}/K{row}"
        average.number_format = brand.HOURS_FORMAT

    for offset, value in enumerate(member.history[:3]):
        cell = ws.cell(row=row, column=O_COL + offset)
        cell.value = NA if value is None else round(value, 4)
        if value is not None:
            cell.number_format = brand.HOURS_FORMAT

    if member.occurrence > 0:                       # blank at zero, matching the samples
        ws.cell(row=row, column=R_COL, value=member.occurrence)
    if member.avg_4wk is not None:                  # populated only when R > 0
        ws.cell(row=row, column=S_COL, value=round(member.avg_4wk, 4)) \
            .number_format = brand.HOURS_FORMAT


def _num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def write_general_report(workbook: Workbook, report: WeeklyReport) -> Worksheet:
    ws = workbook.create_sheet(SHEET_NAME)
    _write_banner_and_headers(ws, report)
    settings = report.settings_used
    standard_hours = settings.standard_hours if settings else 7.0
    threshold = settings.red_threshold if settings else 7.0

    row = HEADER_ROW + 1
    member_ranges: list[tuple[int, int]] = []      # (first_member_row, last_member_row)

    for dept in report.departments:
        dept_row = row
        cell = ws.cell(row=dept_row, column=1, value=dept.name)
        cell.font = brand.BOLD
        for offset, day in enumerate(report.window):
            if day in dept.hours:
                c = ws.cell(row=dept_row, column=FIRST_DATE_COL + offset,
                            value=round(dept.hours[day], 2))
                c.font = brand.BOLD
                c.number_format = brand.HOURS_FORMAT
        t = ws.cell(row=dept_row, column=TOTAL_COL, value=round(dept.grand_total, 2))
        t.font = brand.BOLD
        t.number_format = brand.HOURS_FORMAT

        row += 1
        first_member = row
        for member in dept.members:
            _write_member(ws, row, member, report.window, standard_hours)
            row += 1
        last_member = row - 1

        if last_member >= first_member:
            # SUM and COUNT over EXACTLY the member rows — the legacy sheet's
            # SUM(M25:M40) stopped one row short of Development's 17th member.
            span = f"M{first_member}:M{last_member}"
            ws.cell(row=dept_row, column=M_COL, value=f"=SUM({span})").font = brand.BOLD
            ws.cell(row=dept_row, column=N_COL,
                    value=f"=M{dept_row}/T{dept_row}").font = brand.BOLD
            ws.cell(row=dept_row, column=T_COL, value=f"=COUNT({span})")
            # Live formulas, not cached values: the reader can see the split
            # add up over exactly this department's member rows, the same way
            # M and T already prove themselves.
            ws.cell(row=dept_row, column=U_COL,
                    value=f"=SUM(U{first_member}:U{last_member})").font = brand.BOLD
            ws.cell(row=dept_row, column=V_COL,
                    value=f"=SUM(V{first_member}:V{last_member})").font = brand.BOLD
            member_ranges.append((first_member, last_member))

    # --- Grand Total
    total_row = row
    ws.cell(row=total_row, column=1, value="Grand Total").font = brand.BOLD
    for offset, day in enumerate(report.window):
        value = sum(d.hours.get(day, 0.0) for d in report.departments)
        if value:
            c = ws.cell(row=total_row, column=FIRST_DATE_COL + offset, value=round(value, 2))
            c.font = brand.BOLD
            c.number_format = brand.HOURS_FORMAT
    g = ws.cell(row=total_row, column=TOTAL_COL, value=round(report.grand_total, 2))
    g.font = brand.BOLD
    g.number_format = brand.HOURS_FORMAT
    if member_ranges:
        parts = ",".join(f"K{a}:K{b}" for a, b in member_ranges)
        ws.cell(row=total_row, column=11, value=f"=SUM({parts})").font = brand.BOLD
        parts_l = ",".join(f"L{a}:L{b}" for a, b in member_ranges)
        ws.cell(row=total_row, column=12, value=f"=SUM({parts_l})").font = brand.BOLD
        parts_m = ",".join(f"M{a}:M{b}" for a, b in member_ranges)
        ws.cell(row=total_row, column=M_COL, value=f"=AVERAGE({parts_m})").font = brand.BOLD
        parts_t = ",".join(f"T{a}" for a, _ in member_ranges)
        ws.cell(row=total_row, column=T_COL, value=f"=SUM({_dept_rows(member_ranges)})")
    for col, letter in ((U_COL, "U"), (V_COL, "V")):
        span = ",".join(f"{letter}{lo}:{letter}{hi}" for lo, hi in member_ranges)
        # Summed over MEMBER rows, not department rows -- summing the department
        # subtotals would double-count if a department row were ever included
        # in another range.
        ws.cell(row=total_row, column=col,
                value=f"=SUM({span})" if span else 0).font = brand.BOLD

    # --- conditional formatting
    for first, last in member_ranges:
        ws.conditional_formatting.add(f"M{first}:M{last}", brand.red_rule(threshold))
        ws.conditional_formatting.add(
            f"{get_column_letter(O_COL)}{first}:{get_column_letter(O_COL + 2)}{last}",
            brand.red_rule(threshold))
    if member_ranges:
        r_range = f"R{HEADER_ROW + 1}:R{total_row}"
        ws.conditional_formatting.add(r_range, brand.strong_red_rule(2))
        ws.conditional_formatting.add(r_range, brand.amber_rule(1))
    _renumber_conditional_priorities(ws)

    for column, width in COL_WIDTHS.items():
        ws.column_dimensions[column].width = width
    ws.freeze_panes = ws.cell(row=HEADER_ROW + 1, column=2)
    return ws


def _renumber_conditional_priorities(ws) -> None:
    """Make every cfRule priority unique on this sheet, keeping their order.

    **This is what made Excel demand a repair before it would open the workbook.**
    Excel requires conditional-formatting priorities to be unique within a
    worksheet. openpyxl auto-numbers each rule as it is added (1, 2, 3 ...), while
    `brand.strong_red_rule` and `brand.amber_rule` pin 1 and 2 explicitly to fix
    their precedence against each other. With ten auto-numbered rules already on
    the sheet, that produced priorities 1 and 2 twice over -- invalid, so Excel
    repaired the file, and repairing silently drops the formatting it objected to.

    The pinned values are still the right idea: precedence between those two rules
    must not depend on which `add()` call happens first. Sorting by the existing
    priority preserves exactly that ordering -- Python's sort is stable, so rules
    that tie keep the order they were added in -- and then renumbering sequentially
    satisfies Excel. Ordering *between* disjoint ranges carries no meaning, so
    interleaving them is harmless.

    Call this once, after every `conditional_formatting.add()` for the sheet.
    """
    rules = [rule for cf in ws.conditional_formatting for rule in cf.rules]
    for index, rule in enumerate(sorted(rules, key=lambda r: r.priority or 0), start=1):
        rule.priority = index


def _dept_rows(member_ranges: Sequence[tuple[int, int]]) -> str:
    """T cells of each department row: the row immediately above each member block."""
    return ",".join(f"T{first - 1}" for first, _ in member_ranges)


def _union_headers(records: Sequence[Mapping[str, object]]) -> list[str]:
    """Every key across ALL records, first-seen order.

    Taking headers from records[0] alone silently dropped any column present
    only in a later record. fetch_ledger concatenates the YTD and Last Year
    exports in January, and observed exports have had 14, 16 and 18 columns
    with differing extras -- so a column unique to the Last Year file would
    vanish from the audit sheet while the computed numbers stayed correct
    (those are parsed per file, by name). The audit trail is the point of
    this sheet, so it must not be the lossy part.
    """
    seen: dict[str, None] = {}
    for record in records:
        for key in record:
            seen.setdefault(key, None)
    return list(seen)


def _force_text(cell, value: object) -> None:
    """Store a leading-"=" string as text, so Excel never parses it as a formula.

    **This is what made Excel demand a repair before it would open the workbook.**
    openpyxl turns any string beginning with "=" into a formula: it strips the "="
    and writes the remainder inside `<f>`. Portal free text really does contain
    such values -- a ticket description arrived as an RFC 2047 encoded mail
    subject:

        =?iso-8859-1?Q?FW:_[Future-Ready_Program]_Mandatory_Customer_Accounts_...

    which is not valid Excel syntax, so the file was invalid. Measured: **one such
    row out of 42,038** was enough. Excel automation could not open the workbook at
    all, not even with CorruptLoad=xlRepairFile, and interactively it demanded a
    repair -- which silently discards the content it objects to.

    Only "=" matters here: openpyxl's value setter treats "+", "-" and "@" as
    ordinary text (verified -- "-9.72" is written as an inline string), so widening
    this would change nothing except which cells get a redundant type assignment.
    """
    if isinstance(value, str) and value.startswith("="):
        cell.data_type = "s"


def _write_export_sheet(workbook: Workbook, records: Sequence[Mapping[str, object]]) -> None:
    ws = workbook.create_sheet("export")
    headers = list(_union_headers(records))
    ws.append(headers)
    for record in records:
        values = [record.get(h) for h in headers]
        ws.append(values)
        # The `any()` guard keeps this off the hot path: 42,000 rows of portal data
        # carried exactly one such cell, so paying for a per-cell fixup on every row
        # would be a lot of work to change nothing.
        if any(isinstance(v, str) and v.startswith("=") for v in values):
            for cell, value in zip(ws[ws.max_row], values):
                _force_text(cell, value)


class WorkbookLocked(Exception):
    """The target workbook, or the folder it lives in, could not be written to
    because something else holds a lock on it."""


def _is_lock_error(exc: OSError) -> bool:
    """True for the lock-indicating failures the GUI can tell the user how to
    fix: any PermissionError, or an OSError carrying Windows' sharing/lock
    violation codes (32 ERROR_SHARING_VIOLATION, 33 ERROR_LOCK_VIOLATION).

    Deliberately narrow: a disk-full OSError has neither, and must propagate
    unchanged -- telling the user to close Excel when the disk is full sends
    them after the wrong problem. getattr() keeps this correct on platforms
    where OSError has no winerror attribute at all.
    """
    if isinstance(exc, PermissionError):
        return True
    return getattr(exc, "winerror", None) in (32, 33)


def write_workbook(
    report: WeeklyReport,
    path: str | Path,
    *,
    raw_records: Iterable[Mapping[str, object]] | None = None,
    billable_flags: Sequence[object] | None = None,
    billable_note: str = "",
) -> Path:
    """Write the workbook. Sheets: General Report, export (if any), Validation,
    Billable Review (whenever a review was run, even if it found nothing).

    Written to a temp file in the target's own directory and then os.replace()d
    into place, so a failure partway through (disk full, process killed) leaves
    the previous workbook untouched instead of a half-written one in its place.
    A temp file elsewhere (e.g. the system temp dir) would make the replace a
    cross-filesystem copy, which is not atomic -- it must stay next to target.

    A lock on either the target's directory (mkstemp, e.g. OneDrive holding a
    sync lock mid-sync) or the target file itself (os.replace, e.g. Excel has
    it open) is translated to WorkbookLocked so every caller -- GUI, CLI,
    replay script -- gets the same actionable error instead of a bare
    PermissionError/OSError traceback.
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    try:
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, suffix=".xlsx.tmp")
    except OSError as exc:
        if _is_lock_error(exc):
            raise WorkbookLocked(
                f"{target.parent} could not be written to — it is most "
                f"likely locked by OneDrive sync or a permissions issue. "
                f"Wait for syncing to finish and try again. The previous "
                f"workbook is untouched.") from exc
        raise

    tmp_path = Path(tmp_name)
    try:
        os.close(fd)
        workbook = Workbook()
        workbook.remove(workbook.active)
        write_general_report(workbook, report)

        records = list(raw_records) if raw_records is not None else []
        if records:
            _write_export_sheet(workbook, records)

        write_validation_sheet(workbook, report)
        if billable_flags is not None:
            # Written even when empty: a sheet that disappears on a clean week is
            # indistinguishable from a feature that broke.
            from wtr.report.billable_sheet import write_billable_sheet
            write_billable_sheet(workbook, list(billable_flags), note=billable_note)
        workbook.save(tmp_path)
        try:
            os.replace(tmp_path, target)
        except OSError as exc:
            if _is_lock_error(exc):
                raise WorkbookLocked(
                    f"{target} could not be replaced — it is most likely "
                    f"open in Excel. Close it and try again. The previous "
                    f"workbook is untouched.") from exc
            raise
    finally:
        tmp_path.unlink(missing_ok=True)
    return target
