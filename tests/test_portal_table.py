from __future__ import annotations

import pytest

from wtr.portal.paging import LEAVES_PAGER
from wtr.portal.table import read_all_rows


class FakePage:
    """Minimal stand-in exercising the paging loop without a browser.

    Mirrors the full surface `_PlaywrightAdapter` exposes to `read_all_rows`,
    including `wait_tick()` -- the settle-and-retry hook `_wait_for_change`
    polls after every click. A fake that omitted it (or that the loop only
    called for the real adapter) would let rule 2 -- wait for the row key to
    change, never sleep blindly -- go completely unexercised by every test in
    this file, since all of them use `adapter="fake"`.
    """

    def __init__(self, pages, next_enabled_for=None, pager_exists=True):
        self.pages = pages
        self.page_no = 0
        self.select_calls = []
        self.next_clicks = 0
        self.wait_ticks = 0
        self.ready_waits = 0
        self.calls = []
        self._pager_exists = pager_exists
        self._next_enabled_for = (next_enabled_for
                                  if next_enabled_for is not None
                                  else len(pages) - 1)

    # -- the surface read_all_rows uses
    def wait_ready(self):
        self.ready_waits += 1
        self.calls.append("wait_ready")

    def pager_present(self):
        return self._pager_exists

    def table_headers(self):
        self.calls.append("table_headers")
        return ["ID", "Type", "User"]

    def table_rows(self):
        return self.pages[self.page_no]

    def select_rows_per_page(self, value):
        self.select_calls.append(value)

    def next_enabled(self):
        return self.page_no < self._next_enabled_for

    def click_next(self):
        self.next_clicks += 1
        self.page_no += 1

    def wait_tick(self):
        self.wait_ticks += 1


def test_reads_every_page_and_stops_when_next_is_disabled():
    pages = [[["1", "Leave", "a"]], [["2", "Sick", "b"]], [["3", "Leave", "c"]]]
    headers, rows = read_all_rows(FakePage(pages), key_header="ID",
                                  pager=LEAVES_PAGER, adapter="fake")
    assert headers == ["ID", "Type", "User"]
    assert [r[0] for r in rows] == ["1", "2", "3"]


def test_sets_rows_per_page_before_reading():
    page = FakePage([[["1", "Leave", "a"]]])
    read_all_rows(page, key_header="ID", pager=LEAVES_PAGER, adapter="fake")
    assert page.select_calls == ["100"]


def test_deduplicates_by_key_so_a_stuck_pager_cannot_double_count():
    """If the pager reports enabled but the content never changes -- a click
    that never actually took effect -- the loop must stop rather than spin,
    and must not re-harvest page one's rows as if they were a new page.

    `next_enabled_for=1` makes the pager claim a second page exists; `stuck`
    gives that "second page" the exact same content as the first. Detecting
    this requires genuinely polling via `wait_tick()` (asserted below), not
    a single glance -- a fake that let `_wait_for_change` run once and give
    up, or skipped it outright, would make this pass for the wrong reason.
    """
    stuck = [[["1", "Leave", "a"]], [["1", "Leave", "a"]]]
    page = FakePage(stuck, next_enabled_for=1)
    _, rows = read_all_rows(page, key_header="ID", pager=LEAVES_PAGER,
                            adapter="fake")
    assert [r[0] for r in rows] == ["1"]
    # If this were 0, the stop-before-double-counting came from somewhere
    # other than the poll-for-change loop this test is meant to exercise.
    assert page.wait_ticks > 0


def test_deduplicates_by_key_when_a_later_page_repeats_an_earlier_row():
    """Direct test of the `seen`-key safety net, independent of stuck-pager
    detection. Here the pager genuinely advances -- the first row's key
    changes on every click, so `_wait_for_change` reports success each time
    without retrying -- but page two happens to repeat a key page one
    already yielded. That row must be counted once, not twice.
    """
    pages = [
        [["1", "Leave", "a"], ["2", "Leave", "b"]],
        [["2", "Leave", "b"], ["3", "Leave", "c"]],
    ]
    _, rows = read_all_rows(FakePage(pages, next_enabled_for=1),
                            key_header="ID", pager=LEAVES_PAGER, adapter="fake")
    assert [r[0] for r in rows] == ["1", "2", "3"]


class SlowToUpdatePage(FakePage):
    """The first row's key only changes after a couple of settle ticks --
    modelling real DOM re-render lag between a click and the new rows
    appearing. Proves `_wait_for_change` actually retries across multiple
    `wait_tick()` calls, rather than checking once (or assuming success
    without checking at all)."""

    def __init__(self, pages, ticks_before_visible):
        super().__init__(pages)
        self._ticks_before_visible = ticks_before_visible
        self._ticks_since_click = 0
        self._advance_to = None

    def click_next(self):
        self.next_clicks += 1
        self._advance_to = self.page_no + 1
        self._ticks_since_click = 0

    def table_rows(self):
        if (self._advance_to is not None
                and self._ticks_since_click >= self._ticks_before_visible):
            self.page_no = self._advance_to
            self._advance_to = None
        return self.pages[self.page_no]

    def wait_tick(self):
        self.wait_ticks += 1
        self._ticks_since_click += 1


def test_wait_for_change_polls_across_settle_ticks_before_succeeding():
    pages = [[["1", "Leave", "a"]], [["2", "Leave", "b"]]]
    page = SlowToUpdatePage(pages, ticks_before_visible=2)
    _, rows = read_all_rows(page, key_header="ID", pager=LEAVES_PAGER,
                            adapter="fake")
    assert [r[0] for r in rows] == ["1", "2"]
    assert page.wait_ticks >= 2


def test_raises_when_the_key_header_is_absent():
    class NoKey(FakePage):
        def table_headers(self):
            return ["Type", "User"]

    with pytest.raises(KeyError, match="ID"):
        read_all_rows(NoKey([[["Leave", "a"]]]), key_header="ID",
                      pager=LEAVES_PAGER, adapter="fake")


def test_raises_at_max_pages_rather_than_silently_truncating():
    """Hitting the cap while the pager still offers more pages is data loss.

    Concrete scenario: if select_rows_per_page silently fails and the table
    falls back to 10 rows a page, the 819-record leaves table needs 82 pages.
    Returning 40 pages' worth with no signal would look like a clean harvest
    of less than half the data -- the exact silent-truncation failure this
    module exists to prevent. Raise instead.
    """
    always_more = [[[str(i), "Leave", "x"]] for i in range(50)]
    with pytest.raises(RuntimeError, match="max_pages"):
        read_all_rows(FakePage(always_more, next_enabled_for=99),
                      key_header="ID", pager=LEAVES_PAGER,
                      adapter="fake", max_pages=3)


def test_does_not_raise_when_the_last_page_lands_exactly_on_the_cap():
    """Exhausting the table on the final allowed page is a complete harvest."""
    pages = [[[str(i), "Leave", "x"]] for i in range(3)]
    _, rows = read_all_rows(FakePage(pages), key_header="ID",
                            pager=LEAVES_PAGER, adapter="fake", max_pages=3)
    assert [r[0] for r in rows] == ["0", "1", "2"]


def test_waits_for_the_table_before_reading_headers():
    """Angular renders the table AFTER domcontentloaded.

    Measured 500-1000 ms late on all three portal table pages. Reading headers
    first yields [] and read_all_rows raises "table has no 'ID' column;
    found []" -- which is exactly how the first real run failed.
    """
    page = FakePage([[["1", "Leave", "a"]]])
    read_all_rows(page, key_header="ID", pager=LEAVES_PAGER, adapter="fake")
    assert page.ready_waits == 1
    assert page.calls.index("wait_ready") < page.calls.index("table_headers")


def test_raises_when_the_pager_button_is_absent_entirely():
    """An absent pager means a WRONG SELECTOR; a disabled one means exhausted.

    Conflating them is silent data loss: keying the leaves pager on aria-label
    instead of title matched zero buttons, so next_enabled() returned False,
    the loop concluded "no more pages", and the 819-record table yielded its
    first 100 rows while reporting success.
    """
    page = FakePage([[["1", "Leave", "a"]]], pager_exists=False)
    with pytest.raises(RuntimeError, match="no pager button matched"):
        read_all_rows(page, key_header="ID", pager=LEAVES_PAGER, adapter="fake")


class StalledPage(FakePage):
    """The pager keeps offering another page but the content never changes --
    a re-render slower than MAX_WAIT_MS, e.g. the portal under load."""

    def __init__(self, rows_per_page):
        page = [[str(i), "Leave", "x"] for i in range(rows_per_page)]
        super().__init__([page], next_enabled_for=99)

    def click_next(self):
        self.next_clicks += 1          # click registers, content never updates


def test_raises_when_a_full_page_stalls_rather_than_returning_a_partial_harvest():
    """The pager offered another page, the page we left was FULL, and the
    content never changed. That is a slow re-render, not the end of the table.

    Returning here handed back 100 of 819 leave records with no error: everyone
    whose leave sat in the missing 719 got absent_days=0, so days_reported was
    too high, their average too low, and they were flagged as under 7 hours for
    days they were on approved leave.
    """
    with pytest.raises(RuntimeError, match="pagination stalled"):
        read_all_rows(StalledPage(100), key_header="ID", pager=LEAVES_PAGER,
                      adapter="fake", rows_per_page="100")


def test_a_short_final_page_that_stalls_exits_cleanly_without_raising():
    """The counterpart: a portal that leaves Next enabled on the last page.

    A genuine last page is SHORT -- fewer rows than rows_per_page -- which is
    what tells it apart from a stalled full page. This must NOT raise, or every
    such table would fail.
    """
    _, rows = read_all_rows(StalledPage(3), key_header="ID", pager=LEAVES_PAGER,
                            adapter="fake", rows_per_page="100")
    assert len(rows) == 3


def test_select_rows_per_page_raises_when_no_select_exists():
    """A table whose page size cannot be set cannot be reliably harvested.

    This used to no-op silently, leaving the table at its 10-row default while
    the caller believed it held 100 -- so every page read as "short" against the
    requested size and a genuine pagination stall returned partial data with no
    error. Leaves survived on max_pages alone (82 pages needed at 10/page);
    holidays and users would not have, both being under 40 pages at 10/page.
    """
    from wtr.portal.table import _PlaywrightAdapter

    class NoSelect:
        def locator(self, sel):
            class L:
                def count(self): return 0
                @property
                def first(self): return self
            return L()

    adapter = _PlaywrightAdapter(NoSelect(), LEAVES_PAGER)
    with pytest.raises(RuntimeError, match="no rows-per-page"):
        adapter.select_rows_per_page("100")
