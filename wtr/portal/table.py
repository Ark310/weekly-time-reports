"""Read an entire paginated Angular data table.

Two rules, both learned by breaking them during recon:

1. Set rows-per-page with Playwright's select_option, NEVER by assigning
   select.value plus a synthetic change event. Doing the latter made the
   pagination controls vanish from the DOM entirely.
2. Advance by waiting for the first row's key to CHANGE, not by sleeping. A
   fixed delay silently re-reads page one, and a harvest ends up with 100 of
   819 rows while looking like it succeeded.

`adapter="fake"` lets the paging loop be tested against a stand-in object
with no browser; the default path drives a real Playwright Page. The two
adapters expose the *same* surface -- including `wait_tick()`, the
settle-and-retry hook the loop polls after every click -- so that rule 2 is
actually exercised by the fake-adapter test suite rather than bypassed by it.
A special case that skipped the wait for `adapter == "fake"` would leave the
one rule this module exists to enforce untested by every test that uses it.
"""
from __future__ import annotations

from typing import Any

from wtr.portal.paging import PagerSelectors, header_index

SETTLE_MS = 250
# 12s was far out of step with what this code knows about this portal
# elsewhere: expect_download uses 180s and the report modal 300s.
MAX_WAIT_MS = 90_000


class _PlaywrightAdapter:
    """Wraps a Playwright Page in the small surface the paging loop needs."""

    def __init__(self, page: Any, pager: PagerSelectors) -> None:
        self.page = page
        self.pager = pager

    def wait_ready(self) -> None:
        """Wait for Angular to render the table before anything is read.

        The SPA fires domcontentloaded BEFORE the table exists — measured at
        500-1000 ms later on all three table pages. Reading headers immediately
        returns [] and read_all_rows then raises "table has no 'ID' column;
        found []". The rows-per-page <select> appears on the same tick, so
        waiting for the header cells covers both.
        """
        self.page.wait_for_selector("table thead th", state="attached")

    def pager_present(self) -> bool:
        """Whether the pager button EXISTS, regardless of enabled state.

        Absent and disabled mean opposite things and must not be conflated: a
        disabled button means the table is exhausted, while an absent one means
        the selector is wrong. Treating a wrong selector as "no more pages"
        silently truncated the 819-record leaves table to its first 100 rows.
        """
        return bool(self.page.locator(self.pager.selector()).count())

    def table_headers(self) -> list[str]:
        return self.page.eval_on_selector_all(
            "table thead th", "els => els.map(e => e.textContent.trim())")

    def table_rows(self) -> list[list[str]]:
        return self.page.eval_on_selector_all(
            "table tbody tr",
            "els => els.map(tr => Array.from(tr.querySelectorAll('td'))"
            ".map(td => td.textContent.trim()))")

    def select_rows_per_page(self, value: str) -> None:
        """Set rows-per-page, raising if it cannot actually be applied.

        select_option dispatches trusted events; a synthetic change does not --
        the latter made the pager vanish from the DOM during recon.

        This used to no-op silently when no <select> matched. That was the real
        hole behind a partial-harvest path: the table stayed at its 10-row
        default while the caller believed it held 100, so every page read as
        "short" against the requested size and a genuine pagination stall
        returned partial data with no error. A table whose page size we cannot
        set is a table we cannot reliably harvest, so say so here rather than
        guess downstream.
        """
        select = self.page.locator("select").first
        if not select.count():
            raise RuntimeError(
                "no rows-per-page <select> found on this page, so the table is "
                "stuck at its default page size. Refusing to continue: the "
                "harvest could silently return one default-sized page")
        select.select_option(value)
        self.page.wait_for_timeout(1_500)

    def next_enabled(self) -> bool:
        btn = self.page.locator(self.pager.selector()).first
        return bool(btn.count()) and btn.is_enabled()

    def click_next(self) -> None:
        self.page.locator(self.pager.selector()).first.click()

    def wait_tick(self) -> None:
        self.page.wait_for_timeout(SETTLE_MS)


def read_all_rows(page: Any, *, key_header: str, pager: PagerSelectors,
                  rows_per_page: str = "100", max_pages: int = 40,
                  adapter: str = "playwright") -> tuple[list[str], list[list[str]]]:
    """Return (headers, all rows) across every page of one table.

    Raises KeyError if `key_header` is not a column, and RuntimeError if the
    pager button is absent, if `max_pages` is exhausted while the pager still
    reports more pages, or if a FULL page stalls -- returning a partial harvest
    silently would look exactly like a complete one, which is the failure this
    module exists to prevent.

    Residual, stated rather than hidden: the stalled-page check distinguishes a
    slow re-render from a genuine last page by whether the page just left was
    full, measured against the OBSERVED size of page one. A portal that left
    Next *enabled* on a full final page would therefore raise when it should
    not. That is a FALSE ALARM, not silent data loss, which is the direction
    this module errs in deliberately -- the message says so -- and the observed
    portal disables First/Previous/Next correctly, so it does manage that state.
    """
    view = page if adapter == "fake" else _PlaywrightAdapter(page, pager)

    view.wait_ready()
    view.select_rows_per_page(rows_per_page)
    headers = view.table_headers()
    index = header_index(headers)
    if key_header not in index:
        raise KeyError(
            f"table has no {key_header!r} column; found {sorted(index)}")
    key_at = index[key_header]

    if not view.pager_present():
        # A missing pager button is indistinguishable from an exhausted table
        # once you only ask "is next enabled?". That conflation silently
        # truncated the 819-record leaves table to 100 rows when this pager was
        # keyed on aria-label instead of title. Fail loudly instead.
        raise RuntimeError(
            f"no pager button matched {pager.selector()!r}; the selector is "
            f"wrong for this page, so pagination would stop after page one "
            f"and the harvest would silently be partial")

    seen: set[str] = set()
    collected: list[list[str]] = []
    exhausted = False
    for _ in range(max_pages):
        _collect_page(view, key_at, seen, collected)

        if not view.next_enabled():
            exhausted = True
            break
        page_was_full = len(view.table_rows()) >= int(rows_per_page)
        before = _first_key(view, key_at)
        view.click_next()
        if not _wait_for_change(view, key_at, before):
            if page_was_full:
                # The pager said another page existed, the page we just left was
                # FULL, and the content never changed within MAX_WAIT_MS. That is
                # a slow re-render, not the end of the table -- returning here
                # would hand back a partial harvest reporting success, which is
                # this module's own stated failure mode. A short page, by
                # contrast, is a genuine last page on a portal that leaves Next
                # enabled, so it exits cleanly below.
                raise RuntimeError(
                    f"pagination stalled after {len(collected)} row(s): the pager "
                    f"offered another page and the last page was full "
                    f"({rows_per_page} rows), but the content did not change "
                    f"within {MAX_WAIT_MS} ms. Refusing to return a partial "
                    f"harvest that would look complete. If this portal instead "
                    f"leaves Next enabled on a full final page, this is a false "
                    f"alarm rather than a slow re-render")
            exhausted = True            # short page: genuinely the end
            break

    if not exhausted:
        # Never return a partial harvest that looks complete. If rows-per-page
        # silently failed and the table fell back to 10 a page, the 819-record
        # leaves table would need 82 pages — handing back 40 pages' worth with
        # no signal is the silent truncation this module exists to prevent.
        raise RuntimeError(
            f"stopped at max_pages={max_pages} with {len(collected)} row(s) "
            f"while the pager still offered more; the harvest is incomplete")
    return headers, collected


def _collect_page(view: Any, key_at: int, seen: set[str],
                  collected: list[list[str]]) -> None:
    """Append rows from the current page, skipping keys already collected."""
    for row in view.table_rows():
        if key_at >= len(row):
            continue
        key = str(row[key_at]).strip()
        if key and key not in seen:
            seen.add(key)
            collected.append(list(row))


def _first_key(view: Any, key_at: int) -> str | None:
    rows = view.table_rows()
    if not rows or key_at >= len(rows[0]):
        return None
    return str(rows[0][key_at]).strip()


def _wait_for_change(view: Any, key_at: int, before: str | None) -> bool:
    """Poll until the first row's key differs. True if it changed in time."""
    waited = 0
    while waited < MAX_WAIT_MS:
        if _first_key(view, key_at) != before:
            return True
        view.wait_tick()
        waited += SETTLE_MS
    return False
