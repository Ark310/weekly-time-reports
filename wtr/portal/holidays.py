"""Read the company calendar from /timeledger/holidays.

Observed: columns Id | Name | Type | Date | Location | Actions, 50 records
spanning 2019-10-05 to 2026-08-14. Types Holiday and Working Day. Locations
Offshore, Onshore and Karachi.

This adapter filters NOTHING. The engine applies the location filter and
reports every rejected entry as a deviation -- a mis-cased "OFFSHORE" would
otherwise silently leave Regular Days at 4.86 instead of 3.86 and shift every
average ~20%. Preserve the text exactly as the portal gives it.
"""
from __future__ import annotations

from collections.abc import Sequence

from wtr.core.model import CalendarEntry, Deviation
from wtr.portal.browser import PortalBrowser
from wtr.portal.leaves import parse_portal_date
from wtr.portal.paging import HOLIDAYS_PAGER, cell, header_index
from wtr.portal.table import read_all_rows

HOLIDAYS_PATH = "/timeledger/holidays"


def parse_calendar_rows(rows: Sequence[Sequence[str]], headers: Sequence[str]
                        ) -> tuple[list[CalendarEntry], list[Deviation]]:
    """Turn scraped rows into CalendarEntries, preserving type and location text."""
    index = header_index(headers)
    entries: list[CalendarEntry] = []
    deviations: list[Deviation] = []
    for row in rows:
        entry_id = cell(row, index, "Id", default="?")
        name = cell(row, index, "Name")
        try:
            day = parse_portal_date(cell(row, index, "Date"))
        except ValueError as exc:
            deviations.append(Deviation(
                "bad_calendar_date", f"calendar {entry_id} {name!r}",
                f"{exc}; row skipped"))
            continue
        entries.append(CalendarEntry(
            name=name, entry_type=cell(row, index, "Type"), day=day,
            location=cell(row, index, "Location")))
    return entries, deviations


def fetch_holidays(browser: PortalBrowser
                   ) -> tuple[list[CalendarEntry], list[Deviation]]:
    """Page the whole calendar table and parse it."""
    page = browser.new_page()
    try:
        page.goto(f"{browser.base}{HOLIDAYS_PATH}", wait_until="domcontentloaded")
        headers, rows = read_all_rows(page, key_header="Id", pager=HOLIDAYS_PAGER)
    finally:
        page.close()
    return parse_calendar_rows(rows, headers)
