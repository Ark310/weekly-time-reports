"""Pull the time ledger from custom report 84 via its CSV export.

Observed mechanics (docs/recon/2026-07-29-portal-recon.md):
  /reports/custom -> search by description -> the row's "View Data" action ->
  wait for the modal to load -> "Export CSV" -> capture the download.

Export CSV writes the FULL result set, not the visible page: a YTD pull was
36,930 lines for 36,929 rows. The modal's other row actions are Edit and
Delete; only View Data is ever clicked.
"""
from __future__ import annotations

import csv
import time
from datetime import date
from pathlib import Path

from playwright.sync_api import Page

from wtr.core.calendar import monday_of, prior_windows
from wtr.core.model import Deviation, LedgerRow
from wtr.core.normalize import rows_from_dicts
from wtr.portal.browser import PortalBrowser

REPORT_YTD = "Time Ledger Review (YTD)"
REPORT_LAST_YEAR = "Time Ledger Review (Last Year)"


def read_raw_records(path: Path) -> list[dict[str, str]]:
    """Read the export as dicts, keyed by header name.

    utf-8-sig strips the BOM the portal's CSV carries.
    """
    with Path(path).open(newline="", encoding="utf-8-sig") as fh:
        return [dict(r) for r in csv.DictReader(fh) if any(v for v in r.values())]


def parse_ledger_csv(path: Path) -> tuple[list[LedgerRow], list[Deviation]]:
    """Parse an exported CSV into LedgerRows plus anything questionable."""
    return rows_from_dicts(read_raw_records(path))


def needs_last_year(monday: date) -> bool:
    """True when any of the three prior windows falls in an earlier year.

    A YTD report cannot reach December, so a January run needs the Last Year
    report stitched in or the O/P/Q history columns are silently short.
    """
    monday = monday_of(monday)
    return any(w[0].year < monday.year for w in prior_windows(monday, count=3))


def _open_report(page: Page, base: str, report_name: str) -> None:
    """Search for the report and open its data modal via View Data only."""
    page.goto(f"{base}/reports/custom", wait_until="domcontentloaded")
    page.locator('input[placeholder="Search by description"]').fill(report_name)
    page.locator('button:has-text("Search")').first.click()
    row = page.locator("tr", has_text=report_name).first
    row.locator('button[title="View Data"]').click()
    page.get_by_text("Loading...").first.wait_for(state="hidden", timeout=300_000)


def export_report(browser: PortalBrowser, report_name: str,
                  download_dir: Path) -> Path:
    """Open a report and capture its Export CSV download. Returns the saved path.

    Retries the open once: Reports/84/execute was observed returning 500 then
    200 on an immediate retry.
    """
    download_dir = Path(download_dir)
    download_dir.mkdir(parents=True, exist_ok=True)
    page = browser.new_page()
    try:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                _open_report(page, browser.base, report_name)
                break
            except Exception as exc:            # noqa: BLE001 - retry then re-raise
                last_error = exc
                time.sleep(2 * (attempt + 1))
        else:
            raise RuntimeError(
                f"Could not open report {report_name!r} after 3 attempts: "
                f"{type(last_error).__name__}: {last_error}")

        with page.expect_download(timeout=180_000) as info:
            page.locator('button:has-text("Export CSV")').first.click()
        target = download_dir / f"{report_name}.csv"
        info.value.save_as(target)
        if not target.exists() or target.stat().st_size == 0:
            raise RuntimeError(f"Export CSV produced no data for {report_name!r}")
        return target
    finally:
        page.close()


def fetch_ledger(browser: PortalBrowser, monday: date, download_dir: Path
                 ) -> tuple[list[LedgerRow], list[Deviation], list[dict[str, str]]]:
    """Pull the ledger for `monday`'s four-week span.

    Adds the Last Year report only when the window crosses January, which is
    what stops a January run from reporting short history.
    """
    reports = [REPORT_YTD]
    if needs_last_year(monday):
        reports.append(REPORT_LAST_YEAR)

    rows: list[LedgerRow] = []
    deviations: list[Deviation] = []
    records: list[dict[str, str]] = []
    for name in reports:
        path = export_report(browser, name, download_dir)
        raw = read_raw_records(path)
        r, d = rows_from_dicts(raw)
        rows.extend(r)
        deviations.extend(d)
        records.extend(raw)
    return rows, deviations, records
