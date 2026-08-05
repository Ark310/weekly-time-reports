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

from wtr.core.calendar import monday_of, prior_windows, week_window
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


def needs_last_year(monday: date, today: date) -> bool:
    """True when any window we need falls in a year before the one YTD covers.

    The reference year is **`today.year`**, not `monday.year`: "YTD" means
    year-to-date as the PORTAL sees it, so the YTD report holds only rows from
    the calendar year the run happens in. Comparing the target week against its
    own year can never be true for a past year, which silently produced an
    all-zero report:

      * `--week 2025-11-10` run in 2026 pulled only the 2026 YTD report, which
        holds no 2025 rows at all. The export is non-empty, so the empty-export
        guard never fires, and every member came out at H=0.00 with M=0.00, the
        escalation column lit, and **zero deviations printed**.
      * Worse on the DEFAULT path: a run on 2027-01-06 targets the week of
        2026-12-28, whose three prior windows are also 2026. Nothing is
        `< 2026`, so no Last Year report was fetched — and the 2027 YTD report
        contains only Jan 1-2. Every December hour vanished.

    The current window is included for defensiveness, not because it is needed:
    `prior_windows` returns windows strictly BEFORE `monday`, so their start
    years are always <= the current window's, making the current term provably
    redundant at `count=3`. It is kept so a future change to `count` cannot
    reintroduce the gap. An earlier version of this docstring claimed the
    omission was "the other half of the same bug" — that was wrong.
    """
    monday = monday_of(monday)
    windows = [week_window(monday), *prior_windows(monday, count=3)]
    return any(w[0].year < today.year for w in windows)


def coverage_years(today: date) -> set[int]:
    """The only calendar years the two available reports can supply.

    There are exactly two: `Time Ledger Review (YTD)` covers `today.year`, and
    `Time Ledger Review (Last Year)` covers the year before. No report reaches
    further back, and none reaches forward.
    """
    return {today.year, today.year - 1}


def windows_outside_coverage(monday: date, today: date) -> list[list[date]]:
    """Needed windows the portal's two reports cannot supply at all.

    Without this check, a window outside coverage produced the single worst
    output this tool can emit: a NON-EMPTY export with no rows in the window, so
    the empty-export guard stayed silent and no name went unresolved, giving
    every member H=0.00 / M=0.00 with the escalation column lit and **zero
    deviations printed**. `--week 2024-11-04` and any future `--week` both did
    it. Fixing the reference year alone only moved the boundary one year.
    """
    monday = monday_of(monday)
    years = coverage_years(today)
    windows = [week_window(monday), *prior_windows(monday, count=3)]
    return [w for w in windows if w[0].year not in years and w[-1].year not in years]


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


def fetch_ledger(browser: PortalBrowser, monday: date, download_dir: Path,
                 today: date
                 ) -> tuple[list[LedgerRow], list[Deviation], list[dict[str, str]]]:
    """Pull the ledger for `monday`'s four-week span.

    Adds the Last Year report whenever any needed window predates `today.year`,
    which is the year the portal's YTD report covers. `today` must be passed
    explicitly rather than read here, so the decision is testable.
    """
    outside = windows_outside_coverage(monday, today)
    if outside:
        spans = ", ".join(f"{w[0]}..{w[-1]}" for w in outside)
        raise RuntimeError(
            f"the portal cannot supply {len(outside)} of the 4 windows this "
            f"report needs: {spans}. Only {sorted(coverage_years(today))} are "
            f"available ('YTD' plus 'Last Year' as of {today}). Refusing to run: "
            f"the export would come back non-empty with no rows in the window, "
            f"producing 0.00 hours for every member with no deviation at all.")

    reports = [REPORT_YTD]
    if needs_last_year(monday, today):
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
