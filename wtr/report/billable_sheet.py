"""The "Billable Review" sheet: internal hours that may be unbilled client work.

Its own sheet rather than lines on the Validation sheet, because it answers a
different question. Validation asks "are these numbers right?"; this asks "did we
bill for this?" -- and it is the sheet somebody sorts and filters, which wants real
columns.

Deliberately NOT in the PDF: agreed to keep the PDF a clean management summary.
"""
from __future__ import annotations

from collections.abc import Sequence

from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from wtr.core.billable_review import (
    Flag, distinct_hours, merge_flags, summarise,
)
from wtr.report import brand

SHEET_NAME = "Billable Review"

COLUMNS: tuple[tuple[str, int], ...] = (
    ("Signal", 26), ("Person", 18), ("Ticket", 10), ("Hours", 9), ("Detail", 96),
)

# Plain-English headings for each signal, so the sheet does not require the reader
# to know the internal kind strings.
SIGNAL_NAMES = {
    "client_owned_ticket": "Large entry on a client's ticket",
    "internal_over_client": "Internal work outweighed client work",
    "single_ticket_concentration": "Most of the week on one ticket",
    "closed_ticket": "Ticket is closed",
    "stale_ticket": "Ticket long untouched",
    "large_entry": "Single entry over 2.5h",
}


def write_billable_sheet(workbook: Workbook, flags: Sequence[Flag],
                         *, note: str = "") -> Worksheet:
    """Write the review. Always writes the sheet, even with nothing to report.

    A sheet that vanishes on a clean week is indistinguishable from a broken
    feature, so the empty case says so in words instead.
    """
    ws = workbook.create_sheet(SHEET_NAME)

    ws.cell(row=1, column=1, value="BILLABLE REVIEW").font = brand.BOLD
    ws.cell(row=2, column=1,
            value=("Internal (Contoso) hours recorded as non-billable that may be "
                   "billable client work. Each row is a prompt to check, not a "
                   "conclusion."))

    row = 4
    if note:
        ws.cell(row=row, column=1, value=note)
        row += 2

    if not flags:
        ws.cell(row=row, column=1,
                value=("Nothing flagged for this week: no internal non-billable "
                       "hours tripped any of the checks."))
        _widths(ws)
        return ws

    # Summary first: the reader wants the shape before the detail.
    ws.cell(row=row, column=1, value="Summary").font = brand.BOLD
    row += 1
    for heading in ("Signal", "Flags", "Hours"):
        cell = ws.cell(row=row, column=("Signal", "Flags", "Hours").index(heading) + 1,
                       value=heading)
        cell.font = brand.HEADER_FONT
        cell.fill = brand.HEADER_FILL
    row += 1
    for kind, count, hours in summarise(flags):
        ws.cell(row=row, column=1, value=SIGNAL_NAMES.get(kind, kind))
        ws.cell(row=row, column=2, value=count)
        ws.cell(row=row, column=3, value=round(hours, 2)) \
            .number_format = brand.HOURS_FORMAT
        row += 1

    # Stated explicitly because the summary above deliberately double-counts: one
    # entry on a closed, stale, client-owned ticket is three rows there. Summing
    # that column would overstate the opportunity several times over.
    ws.cell(row=row, column=1,
            value="Distinct hours involved (each entry counted once)").font = brand.BOLD
    ws.cell(row=row, column=3, value=round(distinct_hours(flags), 2)) \
        .number_format = brand.HOURS_FORMAT
    row += 2

    header_row = row
    for index, (heading, _) in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=header_row, column=index, value=heading)
        cell.font = brand.HEADER_FONT
        cell.fill = brand.HEADER_FILL
    row += 1

    # One row per time entry, carrying every reason it tripped. Two signals
    # about the same entry were two near-identical rows, which is noise; two
    # DIFFERENT entries that share a person, ticket and duration are not the
    # same row, which is why this merges on the ledger's entry id, not those.
    for flag in merge_flags(flags):
        ws.cell(row=row, column=1,
                value=" + ".join(SIGNAL_NAMES.get(k, k) for k in flag.kinds))
        ws.cell(row=row, column=2, value=flag.user)
        # Text, not a number: a ticket id is an identifier, and Excel
        # right-aligning it beside real hours invites reading it as a quantity.
        ws.cell(row=row, column=3, value=str(flag.ticket))
        hours_cell = ws.cell(row=row, column=4, value=round(flag.hours, 2))
        hours_cell.number_format = brand.HOURS_FORMAT
        ws.cell(row=row, column=5, value="  |  ".join(flag.details))
        row += 1

    ws.auto_filter.ref = (f"A{header_row}:"
                          f"{get_column_letter(len(COLUMNS))}{row - 1}")
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)
    _widths(ws)
    return ws


def _widths(ws: Worksheet) -> None:
    for index, (_, width) in enumerate(COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(index)].width = width
