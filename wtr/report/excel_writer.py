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
from wtr.report.flags_sheet import write_flags_sheet
from wtr.report.validation_sheet import write_validation_sheet

SHEET_NAME = "General Report"
NA = "N/A"

HEADERS = (
    "Total Work days this week", "Approved Absent days for the Week",
    "Expected Work Days for the Week", "Expected Hours for the Week",
    "Actual Hours put in this Week", "Difference",
    "Average Daily Recorded Hours", "Ave Daily Hour per Team",
)
FIRST_DATE_COL = 2      # B
TOTAL_COL = 8           # H  Grand Total
I_COL = 9               # I  Total Work days this week
J_COL = 10              # J  Approved Absent days for the Week
K_COL = 11              # K  Expected Work Days for the Week   =MAX(I-J,0)
L_COL = 12              # L  Expected Hours for the Week       =K*standard
M_COL = 13              # M  Actual Hours put in this Week     =SUM(B:G)
N_COL = 14              # N  Difference                        =(L-M)*-1
O_COL = 15              # O  Average Daily Recorded Hours      =H/K
P_COL = 16              # P  Ave Daily Hour per Team
Q_COL = 17              # Q  first of three prior-week columns (Q, R, S)
T_COL = 20              # T  Number of Non Compliant weeks in Past 4 weeks
U_COL = 21              # U  Average Actual Hours in the past 4 weeks
V_COL = 22              # V  Team Count
W_COL = 23              # W  Billable Hours
X_COL = 24              # X  Non-Billable Hours
Y_COL = 25              # Y  Number of LateIn/EarlyOut this Week
LAST_COL = Y_COL

# M and N are new, and they were inserted in the MIDDLE rather than appended --
# the opposite of the rule that put Billable/Non-Billable at the far right. The
# difference is that this layout came from the operator's own hand-edited workbook:
# M and N read as a pair with L beside them ("expected, actual, gap"), and a
# Difference column eight letters away from the expectation it measures is not the
# sheet they asked for. Everything from the old M onward therefore shifts two
# letters right, and every consumer in this repo -- the PDF, the app, the replay
# harness -- moved with it in the same change.
HEADER_ROW = 2
COL_WIDTHS = {
    "A": 22, "B": 9, "C": 9, "D": 9, "E": 9, "F": 9, "G": 9, "H": 11,
    "I": 11, "J": 12, "K": 12, "L": 12, "M": 12, "N": 10, "O": 12, "P": 11,
    "Q": 12, "R": 12, "S": 12, "T": 13, "U": 13, "V": 9, "W": 11, "X": 12,
    "Y": 13,
}
# Tall enough for the longest header to wrap inside a 13-wide column: "Number of Non
# Compliant weeks in Past 4 weeks" takes four lines there. Left to Excel's default
# the row stays one line high and the header is simply cut off, which is what these
# columns did before wrapping was turned on.
HEADER_ROW_HEIGHT = 62


def _banner(ws: Worksheet, column: int, text: str) -> None:
    cell = ws.cell(row=1, column=column, value=text)
    cell.font = brand.BOLD
    cell.alignment = brand.WRAP_LEFT


def _write_banner_and_headers(ws: Worksheet, report: WeeklyReport) -> None:
    _banner(ws, I_COL, "TIME OBSERVATION")
    _banner(ws, Q_COL, "Average hours per expect work Day PAST 4 WEEKS")
    _banner(ws, W_COL, "BILLABLE SPLIT")
    _banner(ws, Y_COL, "PUNCTUALITY")

    def header(column: int, value):
        cell = ws.cell(row=HEADER_ROW, column=column, value=value)
        cell.font = brand.HEADER_FONT
        cell.fill = brand.HEADER_FILL
        cell.alignment = brand.WRAP_HEADER
        return cell

    header(1, "Row Labels").alignment = brand.WRAP_LEFT

    for offset, day in enumerate(report.window):
        cell = header(FIRST_DATE_COL + offset,
                      datetime(day.year, day.month, day.day))
        cell.number_format = brand.DATE_FORMAT

    header(TOTAL_COL, "Grand Total")
    for offset, text in enumerate(HEADERS):
        header(I_COL + offset, text)

    for offset in range(3):
        label = (report.prior_week_labels[offset]
                 if offset < len(report.prior_week_labels) else "")
        header(Q_COL + offset, label)

    header(T_COL, "Number of Non Compliant weeks in Past 4 weeks")
    header(U_COL, "Average Actual Hours in the past 4 weeks")
    header(V_COL, "Team Count")
    header(W_COL, "Billable Hours")
    header(X_COL, "Non-Billable Hours")
    header(Y_COL, "Number of LateIn/EarlyOut this Week")
    ws.row_dimensions[HEADER_ROW].height = HEADER_ROW_HEIGHT


def _write_member(ws: Worksheet, row: int, member: MemberRow,
                  window: Sequence, standard_hours: float) -> None:
    name = ws.cell(row=row, column=1, value=member.username)
    name.alignment = brand.WRAP_LEFT

    for offset, day in enumerate(window):
        col = FIRST_DATE_COL + offset
        hours = member.hours.get(day)
        marker = member.markers.get(day)
        cell = ws.cell(row=row, column=col)

        if hours is not None:
            cell.value = round(hours, 2)
            cell.number_format = brand.HOURS_FORMAT
            cell.alignment = brand.NUMBER_ALIGN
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
            cell.alignment = brand.WRAP_HEADER

    def number(column: int, value, fmt: str = brand.HOURS_FORMAT):
        cell = ws.cell(row=row, column=column, value=value)
        cell.number_format = fmt
        cell.alignment = brand.NUMBER_ALIGN
        return cell

    number(TOTAL_COL, round(member.grand_total, 2))
    number(I_COL, round(member.regular_days, 2))
    number(J_COL, round(member.absent_days, 2))
    number(K_COL, f"=MAX(I{row}-J{row},0)")
    number(L_COL, f"=K{row}*{_num(standard_hours)}")
    # M re-adds the six day columns inside the cell rather than repeating H's cached
    # value, so the sheet proves its total instead of asserting it. N is signed so a
    # surplus reads positive and is not flagged -- see MemberRow.difference.
    first_day = get_column_letter(FIRST_DATE_COL)
    last_day = get_column_letter(FIRST_DATE_COL + 5)
    number(M_COL, f"=SUM({first_day}{row}:{last_day}{row})")
    number(N_COL, f"=(L{row}-M{row})*-1", brand.DIFFERENCE_FORMAT)
    number(W_COL, round(member.billable_hours, 2))
    number(X_COL, round(member.nonbillable_hours, 2))

    average = ws.cell(row=row, column=O_COL)
    average.alignment = brand.NUMBER_ALIGN
    if member.average is None:
        average.value = NA
    else:
        average.value = f"=H{row}/K{row}"
        average.number_format = brand.HOURS_FORMAT

    for offset, value in enumerate(member.history[:3]):
        cell = ws.cell(row=row, column=Q_COL + offset)
        cell.value = NA if value is None else round(value, 4)
        cell.alignment = brand.NUMBER_ALIGN
        if value is not None:
            cell.number_format = brand.HOURS_FORMAT

    if member.occurrence > 0:                  # blank at zero, matching the samples
        number(T_COL, member.occurrence, "0")
    if member.avg_4wk is not None:             # populated only when T > 0
        number(U_COL, round(member.avg_4wk, 4))

    # A COUNT, so "0" not "0.00" -- rendering a headcount to two decimals beside
    # ten columns of hours invites it being read as hours. Blank at zero, matching
    # the non-compliance count in T: a column of noughts hides the ones that matter.
    if member.late_count:
        number(Y_COL, member.late_count, "0")


def _num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def _band(ws: Worksheet, first_row: int, last_row: int) -> None:
    """Draw one box around rows `first_row`..`last_row`, across every column.

    The point is recognition without reading: the operator asked that someone who
    knows nothing about the sheet be able to tell the teams apart, and a boxed block
    does that at a glance where a bold name does not. Borders are a per-cell property
    in Excel -- there is no range-level border -- so the edges are worked out cell by
    cell here rather than set once.
    """
    for row in range(first_row, last_row + 1):
        if first_row == last_row:
            border = brand.DEPT_ONLY_ROW
        elif row == first_row:
            border = brand.DEPT_TOP
        elif row == last_row:
            border = brand.DEPT_BOTTOM
        else:
            border = brand.DEPT_MIDDLE
        for column in range(1, LAST_COL + 1):
            ws.cell(row=row, column=column).border = border


def _write_department(ws: Worksheet, dept_row: int, dept,
                      window: Sequence) -> None:
    """The department's own row: name, its six day totals and its Grand Total."""
    cell = ws.cell(row=dept_row, column=1, value=dept.name)
    cell.font = brand.BOLD
    cell.alignment = brand.WRAP_LEFT

    for offset, day in enumerate(window):
        if day in dept.hours:
            _bold_number(ws, dept_row, FIRST_DATE_COL + offset,
                         round(dept.hours[day], 2))
    _bold_number(ws, dept_row, TOTAL_COL, round(dept.grand_total, 2))


def _bold_number(ws: Worksheet, row: int, column: int, value,
                 fmt: str = brand.HOURS_FORMAT):
    cell = ws.cell(row=row, column=column, value=value)
    cell.font = brand.BOLD
    cell.number_format = fmt
    cell.alignment = brand.NUMBER_ALIGN
    return cell


def _write_department_totals(ws: Worksheet, dept_row: int,
                             first_member: int, last_member: int) -> None:
    """The department's rollups, over EXACTLY its own member rows.

    The legacy sheet's SUM(M25:M40) stopped one row short of Development's 17th
    member, and the hand-edited sheet put Business Services' actual-hours total on
    the CSQA row below it -- the range was right, the row was wrong, so one team
    appeared to have logged another's hours. Both failures are the same failure:
    a range and the row it prints on, maintained separately. Here they are one
    calculation, from the block this department actually occupies.
    """
    averages = f"O{first_member}:O{last_member}"
    # Of the two new columns, M appears on the department row and N does not: a
    # team's actual hours roll up, but a sum of per-person gaps is not a figure
    # anyone would act on.
    _bold_number(ws, dept_row, M_COL, f"=SUM(M{first_member}:M{last_member})")
    _bold_number(ws, dept_row, O_COL, f"=SUM({averages})")
    _bold_number(ws, dept_row, P_COL, f"=O{dept_row}/V{dept_row}")
    _bold_number(ws, dept_row, V_COL, f"=COUNT({averages})", "0")
    # Live formulas, not cached values: the reader can see the split add up over
    # exactly this department's member rows, the same way O and V prove themselves.
    _bold_number(ws, dept_row, W_COL, f"=SUM(W{first_member}:W{last_member})")
    _bold_number(ws, dept_row, X_COL, f"=SUM(X{first_member}:X{last_member})")
    _bold_number(ws, dept_row, Y_COL, f"=SUM(Y{first_member}:Y{last_member})", "0")


def write_general_report(workbook: Workbook, report: WeeklyReport) -> Worksheet:
    ws = workbook.create_sheet(SHEET_NAME)
    _write_banner_and_headers(ws, report)
    settings = report.settings_used
    standard_hours = settings.standard_hours if settings else 7.0
    threshold = settings.red_threshold if settings else 7.0

    row = HEADER_ROW + 1
    member_ranges: list[tuple[int, int]] = []   # (first_member_row, last_member_row)
    dept_rows: list[int] = []

    for dept in report.departments:
        dept_row = row
        dept_rows.append(dept_row)
        _write_department(ws, dept_row, dept, report.window)

        row += 1
        first_member = row
        for member in dept.members:
            _write_member(ws, row, member, report.window, standard_hours)
            row += 1
        last_member = row - 1

        if last_member >= first_member:
            _write_department_totals(ws, dept_row, first_member, last_member)
            member_ranges.append((first_member, last_member))

        for column in range(1, LAST_COL + 1):
            ws.cell(row=dept_row, column=column).fill = brand.DEPT_FILL
        _band(ws, dept_row, max(dept_row, last_member))

    total_row = _write_grand_total(ws, report, row, member_ranges, dept_rows)
    _add_conditional_formatting(ws, member_ranges, total_row, threshold,
                               standard_hours)

    for column, width in COL_WIDTHS.items():
        ws.column_dimensions[column].width = width
    ws.freeze_panes = ws.cell(row=HEADER_ROW + 1, column=2)
    return ws


def _write_grand_total(ws: Worksheet, report: WeeklyReport, total_row: int,
                       member_ranges: Sequence[tuple[int, int]],
                       dept_rows: Sequence[int]) -> int:
    label = ws.cell(row=total_row, column=1, value="Grand Total")
    label.font = brand.BOLD
    label.alignment = brand.WRAP_LEFT

    for offset, day in enumerate(report.window):
        value = sum(d.hours.get(day, 0.0) for d in report.departments)
        if value:
            _bold_number(ws, total_row, FIRST_DATE_COL + offset, round(value, 2))
    _bold_number(ws, total_row, TOTAL_COL, round(report.grand_total, 2))

    if member_ranges:
        def over_members(letter: str) -> str:
            # A one-member department is written "K11", not "K11:K11". Both are valid
            # and identical to Excel, but these formulas are meant to be read in the
            # cell, and a range of one reads like a mistake.
            return ",".join(
                f"{letter}{lo}" if lo == hi else f"{letter}{lo}:{letter}{hi}"
                for lo, hi in member_ranges)

        _bold_number(ws, total_row, K_COL, f"=SUM({over_members('K')})")
        _bold_number(ws, total_row, L_COL, f"=SUM({over_members('L')})")
        # Both M and N carry down to the Grand Total. M is the company's actual
        # hours -- the same figure as H, reached from the member M cells instead of
        # the day columns -- and N the gap against L, on the same sign convention as
        # every member row above it.
        _bold_number(ws, total_row, M_COL, f"=SUM({over_members('M')})")
        _bold_number(ws, total_row, N_COL, f"=(L{total_row}-M{total_row})*-1",
                     brand.DIFFERENCE_FORMAT)
        _bold_number(ws, total_row, O_COL, f"=AVERAGE({over_members('O')})")
        team_counts = ",".join(f"V{r}" for r in dept_rows)
        _bold_number(ws, total_row, V_COL, f"=SUM({team_counts})", "0")
        _bold_number(ws, total_row, Y_COL, f"=SUM({over_members('Y')})", "0")
        for letter, column in (("W", W_COL), ("X", X_COL)):
            # Summed over MEMBER rows, not department rows -- summing the department
            # subtotals would double-count if a department row were ever included in
            # another range.
            _bold_number(ws, total_row, column, f"=SUM({over_members(letter)})")

    for column in range(1, LAST_COL + 1):
        ws.cell(row=total_row, column=column).fill = brand.TOTAL_FILL
    _band(ws, total_row, total_row)
    return total_row


def _add_conditional_formatting(ws: Worksheet,
                                member_ranges: Sequence[tuple[int, int]],
                                total_row: int, threshold: float,
                                standard_hours: float) -> None:
    """Highlighting, over member rows only.

    Department and Grand Total rows are deliberately excluded from the average and
    difference rules. Their O is a SUM of averages, not an average -- SQA's is ~90 --
    so a "below 7" rule there would be meaningless, and a red department row would
    say something the number does not support.
    """
    for first, last in member_ranges:
        # Two tiers on the average, working alongside N: below 6.90 is red in both,
        # while a near miss is yellow in O and N still shows any shortfall at all.
        ws.conditional_formatting.add(f"O{first}:O{last}",
                                      brand.average_red_rule(threshold))
        ws.conditional_formatting.add(f"O{first}:O{last}",
                                      brand.near_miss_rule(standard_hours))
        ws.conditional_formatting.add(f"N{first}:N{last}", brand.shortfall_rule())
        first_prior = get_column_letter(Q_COL)
        last_prior = get_column_letter(Q_COL + 2)
        # The prior weeks use the STANDARD DAY, matching column T's definition of a
        # non-compliant week. The two must agree: a week painted clean in Q:S but
        # counted in T would be a sheet arguing with itself.
        ws.conditional_formatting.add(
            f"{first_prior}{first}:{last_prior}{last}", brand.red_rule(standard_hours))
    if member_ranges:
        t_range = f"T{HEADER_ROW + 1}:T{total_row}"
        ws.conditional_formatting.add(t_range, brand.strong_red_rule(2))
        ws.conditional_formatting.add(t_range, brand.amber_rule(1))
    _renumber_conditional_priorities(ws)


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
    """Write the workbook. Sheets: General Report, Flags, export (if any),
    Validation, Billable Review (whenever a review was run, even if it found
    nothing).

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
        # Straight after the General Report it explains, and always written: a
        # sheet that vanishes on a clean week is indistinguishable from a feature
        # that broke, so on a clean week it says "nothing" in words instead.
        write_flags_sheet(workbook, report)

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
