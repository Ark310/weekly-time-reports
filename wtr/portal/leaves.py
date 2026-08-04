"""Read individual leave records from /timeledger/user-holidays.

Observed: columns ID | Type | From Date | To Date | User | Actions, 819 records,
sorted newest-ID-first, dates M/D/YYYY, types exactly Leave / Half Day / Sick.

There is NO status column -- the portal has no approved/pending/rejected, so
every record is a fact and all of them count. `User` is the portal username,
the same key the ledger uses, so no full-name mapping is needed.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from wtr.core.model import Deviation, LeaveRecord
from wtr.portal.browser import PortalBrowser
from wtr.portal.paging import LEAVES_PAGER, cell, header_index
from wtr.portal.table import read_all_rows

LEAVES_PATH = "/timeledger/user-holidays"


def parse_portal_date(text: str) -> date:
    """Parse the portal's M/D/YYYY. Raises ValueError on anything else."""
    return datetime.strptime(str(text).strip(), "%m/%d/%Y").date()


def parse_leave_rows(rows: Sequence[Sequence[str]], headers: Sequence[str]
                     ) -> tuple[list[LeaveRecord], list[Deviation]]:
    """Turn scraped table rows into LeaveRecords, flagging anything unusable."""
    index = header_index(headers)
    records: list[LeaveRecord] = []
    deviations: list[Deviation] = []
    for row in rows:
        record_id = cell(row, index, "ID", default="?")
        user = cell(row, index, "User")
        if not user:
            deviations.append(Deviation(
                "missing_leave_user", f"leave {record_id}",
                "blank User on the leave row; skipped"))
            continue
        try:
            start = parse_portal_date(cell(row, index, "From Date"))
            end = parse_portal_date(cell(row, index, "To Date"))
        except ValueError as exc:
            deviations.append(Deviation(
                "bad_leave_date", f"{user} leave {record_id}",
                f"{exc}; row skipped"))
            continue
        records.append(LeaveRecord(
            user=user, leave_type=cell(row, index, "Type"),
            from_date=start, to_date=end))
    return records, deviations


def fetch_leaves(browser: PortalBrowser) -> tuple[list[LeaveRecord], list[Deviation]]:
    """Page the whole leaves table and parse it."""
    page = browser.new_page()
    try:
        page.goto(f"{browser.base}{LEAVES_PATH}", wait_until="domcontentloaded")
        headers, rows = read_all_rows(page, key_header="ID", pager=LEAVES_PAGER)
    finally:
        page.close()
    return parse_leave_rows(rows, headers)
