"""Pull the time ledger from custom report 84 via its CSV export.

Observed mechanics (docs/recon/2026-07-29-portal-recon.md):
  /reports/custom -> search by description -> the row's "View Data" action ->
  wait for "Export CSV" to become ENABLED -> click it -> capture the download.

The report executes server-side after View Data, and the Export CSV button is
rendered disabled until it finishes. Waiting for *enabled* is the only reliable
readiness signal the page offers.

Export CSV writes the FULL result set, not the visible page: a YTD pull was
36,930 lines for 36,929 rows. The modal's other row actions are Edit and
Delete; only View Data is ever clicked.
"""
from __future__ import annotations

import csv
import re
import time
from collections import Counter
from datetime import date
from pathlib import Path

from playwright.sync_api import Page

from collections.abc import Iterable

from wtr.core.assemble import HISTORY_WINDOW_COUNT
from wtr.core.calendar import monday_of, prior_windows, week_window
from wtr.core.model import Deviation, LedgerRow
from wtr.core.normalize import rows_from_dicts
from wtr.portal.browser import PortalBrowser

# How long to wait for the modal to arm its Export CSV button.
#
# Measured live on 2026-08-12, and the numbers are the whole reason this constant
# is so large. The server is not the problem: `Reports/84/execute` answered
# **200 in 2.9s**. The wait is all client-side -- the Angular app decrypting the
# AES-GCM envelope and processing every row of a report that returns the full set
# in one response. Four timings of that wait:
#
#     69.5s (warm)   ~135s   ~165s   >180s (timed out)
#
# So the old 30s context default could never have worked, and 180s sits right in
# the middle of the real distribution. 600s is ~3.6x the slowest wait observed.
#
# This grows every week: "YTD" was 36,929 rows in July and 38,659 in August. The
# durable fix is a date-bounded report on the portal side, not a bigger number
# here -- see docs/PHASE2-HANDOFF.md.
READY_TIMEOUT_MS = 600_000

class ExportNotReady(RuntimeError):
    """The modal never armed its Export CSV button.

    Distinct from every other failure in this module because it must NOT be
    retried: the wait is client-side rendering, which is deterministic work, so a
    retry pays the same two-to-three minutes over again and fails the same way.
    """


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


def coverage_refusal(monday: date, today: date) -> str | None:
    """Why this week cannot be run, or None when it can.

    Split out of `fetch_ledger` so the GUI can ask the same question BEFORE
    opening a browser. `fetch_ledger` still raises it -- that check is the one
    that cannot be bypassed -- but reaching it costs a browser launch, a login
    and, past that, an export wait measured between 69s and over 180s. Paying
    all of it to be told the week was never possible is a bad trade, and two
    copies of the wording would be a worse one.
    """
    outside = windows_outside_coverage(monday, today)
    if not outside:
        return None
    spans = ", ".join(f"{w[0]}..{w[-1]}" for w in outside)
    return (
        f"the portal cannot supply {len(outside)} of the 4 windows this "
        f"report needs: {spans}. Only {sorted(coverage_years(today))} are "
        f"available ('YTD' plus 'Last Year' as of {today}). Refusing to run: "
        f"the export would come back non-empty with no rows in the window, "
        f"producing 0.00 hours for every member with no deviation at all.")


_TRAILING_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})\s*$")


def _deviation_date(deviation: Deviation) -> date | None:
    """The date a deviation refers to, from the tail of its subject, or None.

    `rows_from_dicts` builds a bad-duration subject as f"{user} {day.isoformat()}"
    so the date sits at the end. Deviations that carry no date -- `bad_task_date`
    ("{user} row {index}") and `missing_user` ("row {index}") -- return None and
    are deliberately KEPT by the scoping below: a deviation we cannot place is a
    reason to look, never a reason to hide it.
    """
    match = _TRAILING_DATE.search(deviation.subject)
    if match is None:
        return None
    try:
        return date.fromisoformat(match.group(1))
    except ValueError:                      # pragma: no cover - regex guarantees shape
        return None


def reported_window_dates(monday: date) -> set[date]:
    """Every date the report actually covers: the current week plus history."""
    monday = monday_of(monday)
    windows = [week_window(monday), *prior_windows(monday, count=HISTORY_WINDOW_COUNT)]
    return {day for window in windows for day in window}


def scope_deviations_to_windows(
    deviations: Iterable[Deviation], monday: date,
) -> list[Deviation]:
    """Drop deviations about dates this report does not cover.

    `Export CSV` returns the FULL year -- 38,659 rows on a real pull -- and
    `rows_from_dicts` faithfully flags every problem it sees. Surfacing all of
    them made a July report list January's data problems: measured on a real
    Jul 27 - Aug 1 run, 84 of 111 deviations were `bad_duration` and **only 6
    fell inside the four reported windows**. 93% noise trains the operator to
    ignore the one panel that stands between them and shipping a wrong report.

    Deviations with no parseable date are kept, as are the three prior history
    windows -- a problem three weeks back still moves an O/P/Q column.

    `rows_from_dicts` itself is left alone on purpose: it must keep reporting
    everything it saw, because `scripts/replay_samples.py` audits whole sample
    exports through it. Scoping is a presentation concern and belongs here.
    """
    covered = reported_window_dates(monday)
    out: list[Deviation] = []
    for deviation in deviations:
        when = _deviation_date(deviation)
        if when is None or when in covered:
            out.append(deviation)
    return out


def aggregate_deviations(deviations: Iterable[Deviation]) -> list[Deviation]:
    """Collapse identical deviations, appending a count when repeated.

    Four separate blank-duration entries for one person on one day is one thing
    to look at, not four lines to scroll past -- `quinlan` really did have four on
    2026-07-10. First-seen order is preserved so the log stays readable.
    """
    counts = Counter((d.kind, d.subject, d.detail) for d in deviations)
    seen: set[tuple[str, str, str]] = set()
    out: list[Deviation] = []
    for deviation in deviations:
        key = (deviation.kind, deviation.subject, deviation.detail)
        if key in seen:
            continue
        seen.add(key)
        total = counts[key]
        if total > 1:
            deviation = Deviation(deviation.kind, deviation.subject,
                                  f"{deviation.detail} (x{total} occurrences)")
        out.append(deviation)
    return out


def wait_for_export_button(buttons, *, timeout_ms: int = READY_TIMEOUT_MS,
                           poll_ms: int = 2_000, probe_ms: int = 2_000,
                           sleep=None, clock=time.monotonic):
    """Return an **enabled** "Export CSV" button, waiting for the report to finish.

    Two failures this exists to prevent, both seen on a real run that died with
    `Locator.click: Timeout 30000ms exceeded ... element is not enabled`:

    * **The button is rendered disabled while the report is still executing.**
      Clicking it straight away spends the whole default timeout inside `click()`
      retrying `element is not enabled`, and reports the symptom rather than the
      wait that was actually needed.
    * **`.first` can settle on a button that is never enabled.** The page may carry
      more than one "Export CSV"; taking the first match in DOM order pins us to
      whichever that is. Picking the first *enabled* match is what we actually mean,
      and it needs no guess about the modal's markup.

    `sleep` and `clock` are seams so the waiting is testable without a browser.
    """
    if sleep is None:
        def sleep(ms: int) -> None:
            time.sleep(ms / 1000)

    deadline = clock() + timeout_ms / 1000
    while True:
        for index in range(buttons.count()):
            candidate = buttons.nth(index)
            try:
                # A short probe timeout on purpose: is_enabled() otherwise inherits
                # the 30s context default, so one detached element could stall a
                # poll that is meant to take milliseconds.
                if candidate.is_enabled(timeout=probe_ms):
                    return candidate
            except Exception:               # noqa: BLE001 - Angular re-render
                # The element detached between count() and is_enabled(). Not a
                # failure: the next poll re-resolves it.
                continue
        if clock() >= deadline:
            raise ExportNotReady(
                f"the report's Export CSV button was still disabled after "
                f"{timeout_ms // 1000}s. That means the report had not finished "
                f"executing, or it returned no rows at all.")
        sleep(poll_ms)


def _open_report(page: Page, base: str, report_name: str):
    """Search for the report, open its data modal, and return its Export button.

    Returning the button rather than None is what puts readiness *inside* this
    function, and therefore inside `export_report`'s retry loop. It was outside
    before, and that is why a failed report execution surfaced as an unretried
    30-second click timeout.

    This used to wait on `get_by_text("Loading...").wait_for(state="hidden")` with a
    300s budget. That is gone, and its removal is the point: **Playwright treats an
    absent element as hidden**, so the wait was satisfied instantly whenever the text
    never appeared or had already gone, and it could never have caught a report that
    failed to execute. Keeping it alongside a real readiness check would only have
    added 300s to the worst case for no signal.
    """
    page.goto(f"{base}/reports/custom", wait_until="domcontentloaded")
    page.locator('input[placeholder="Search by description"]').fill(report_name)
    page.locator('button:has-text("Search")').first.click()
    row = page.locator("tr", has_text=report_name).first
    row.locator('button[title="View Data"]').click()
    return wait_for_export_button(
        page.locator('button:has-text("Export CSV")'),
        sleep=page.wait_for_timeout)


def export_report(browser: PortalBrowser, report_name: str,
                  download_dir: Path) -> Path:
    """Open a report and capture its Export CSV download. Returns the saved path.

    Retries the open: Reports/84/execute was observed returning 500 then 200 on an
    immediate retry. A report that executes but never arms its Export button now
    fails *inside* `_open_report`, so it is retried too rather than surfacing as an
    unretried click timeout.
    """
    download_dir = Path(download_dir)
    download_dir.mkdir(parents=True, exist_ok=True)
    page = browser.new_page()
    try:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                export_button = _open_report(page, browser.base, report_name)
                break
            except ExportNotReady:
                # Deliberately not retried. The retry below exists for a failed
                # execute call, which fails fast; this one has already spent its
                # full budget waiting on client-side rendering, and repeating that
                # would triple a ten-minute wait to reach the same answer.
                raise
            except Exception as exc:            # noqa: BLE001 - retry then re-raise
                last_error = exc
                time.sleep(2 * (attempt + 1))
        else:
            raise RuntimeError(
                f"Could not open report {report_name!r} after 3 attempts: "
                f"{type(last_error).__name__}: {last_error}")

        with page.expect_download(timeout=180_000) as info:
            export_button.click()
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
    refusal = coverage_refusal(monday, today)
    if refusal:
        raise RuntimeError(refusal)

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

    # Scope THEN aggregate: scoping first means the counts describe only what
    # this report covers, so "x4" never silently includes out-of-window rows.
    scoped = scope_deviations_to_windows(deviations, monday)
    return rows, aggregate_deviations(scoped), records
