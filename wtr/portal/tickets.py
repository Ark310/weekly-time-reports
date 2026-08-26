"""Pull the All Tickets Report, for the billable review's ticket facts.

Measured on 2026-08-26: 60,239 rows, 12.4 MB, **12 seconds** to export. It carries
`id`, `organization`, `status`, `status group`, `days since reported` and
`days since update`, which is everything the billable review needs to tell a closed
ticket from an open one, a stale ticket from a live one, and an internal ticket from
one that belongs to a paying client. 432 of the 434 Contoso tickets in a real week
matched by id.

**Deliberately a separate fetch from `_default_fetcher`'s seam, with its own browser
session.** That costs one extra login (~5s) and one export (~12s), and buys two
things worth more than the time:

* The seven-element fetcher contract is untouched, so every existing fake fetcher in
  the suite keeps working.
* A failure here cannot stop the weekly report. The report is the deliverable; the
  billable review is an extra, and it degrades to "no ticket facts available"
  instead of taking the report down with it.
"""
from __future__ import annotations

from pathlib import Path

from wtr.core.billable_review import TicketFacts, ticket_facts
from wtr.core.model import Deviation
from wtr.portal.browser import PortalBrowser
from wtr.portal.ledger import export_report, read_raw_records

REPORT_ALL_TICKETS = "All Tickets Report"


def fetch_ticket_facts(
    browser: PortalBrowser, download_dir: Path, *,
    report_name: str = REPORT_ALL_TICKETS,
) -> tuple[dict[str, TicketFacts], list[Deviation]]:
    """Export the tickets report and index it by ticket id.

    Returns ({} , [deviation]) rather than raising when the report cannot be had:
    the weekly numbers do not depend on it, and losing the whole run because an
    extra report was slow would be the wrong trade. The deviation makes the loss
    visible instead of silent.
    """
    try:
        path = export_report(browser, report_name, Path(download_dir))
        records = read_raw_records(path)
    except Exception as exc:                    # noqa: BLE001 - reported, not raised
        return {}, [Deviation(
            "tickets_report_unavailable", report_name,
            f"could not be exported ({type(exc).__name__}: {exc}); the billable "
            f"review will skip the checks that need ticket status or age")]

    facts = ticket_facts(records)
    if not facts:
        return {}, [Deviation(
            "tickets_report_unavailable", report_name,
            f"exported {len(records)} row(s) but none carried an id column; the "
            f"billable review will skip the checks that need ticket status or age")]
    return facts, []
