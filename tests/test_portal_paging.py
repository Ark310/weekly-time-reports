from __future__ import annotations

import pytest

from wtr.portal.paging import (
    HOLIDAYS_PAGER, LEAVES_PAGER, USERS_PAGER, PagerSelectors, cell, header_index,
)


def test_header_index_maps_trimmed_header_text_to_position():
    idx = header_index(["ID", " Type ", "From Date", "To Date", "User", "Actions"])
    assert idx == {"ID": 0, "Type": 1, "From Date": 2, "To Date": 3,
                   "User": 4, "Actions": 5}


def test_cell_reads_by_name_not_position():
    """Column order must never be assumed — exports have shifted before."""
    idx = header_index(["User", "Type", "From Date"])
    row = ["oakes", "Half Day", "7/20/2026"]
    assert cell(row, idx, "Type") == "Half Day"
    assert cell(row, idx, "User") == "oakes"


def test_cell_returns_the_default_for_a_missing_header():
    idx = header_index(["User"])
    assert cell(["oakes"], idx, "Department", default="?") == "?"


def test_cell_returns_the_default_for_a_short_row():
    """A row with fewer cells than headers must not raise IndexError."""
    idx = header_index(["User", "Type"])
    assert cell(["oakes"], idx, "Type", default="-") == "-"


def test_cell_strips_whitespace():
    idx = header_index(["Type"])
    assert cell(["  Half Day  "], idx, "Type") == "Half Day"


def test_each_pager_matches_exactly_what_recon_observed():
    """All three are pinned to an observed value — none may be inferred.

    A wrong pager is SILENT: the button is simply not found, pagination stops
    after page one, and the harvest looks successful with a fraction of the rows.

    Sources, docs/recon/2026-07-29-portal-recon.md:
      leaves   /timeledger/user-holidays : title "Next page"  (VERIFIED LIVE;
                 the recon doc said aria-label, which matched zero buttons)
      holidays /timeledger/holidays      : title "Next"        (VERIFIED LIVE)
      users    /admin/users              : title "Next"        (VERIFIED LIVE)
    """
    assert LEAVES_PAGER == PagerSelectors(next_label="Next page", by="title")
    assert HOLIDAYS_PAGER == PagerSelectors(next_label="Next", by="title")
    assert USERS_PAGER == PagerSelectors(next_label="Next", by="title")


def test_leaves_pages_differently_from_the_other_two():
    """The distinction that makes per-page adapters necessary at all.

    Holidays and users happen to share a shape; leaves does not. Asserting the
    inequality directly means a future edit that collapses them into one shared
    constant fails here instead of silently truncating a harvest.
    """
    assert LEAVES_PAGER != HOLIDAYS_PAGER
    assert LEAVES_PAGER.selector() != USERS_PAGER.selector()
    assert HOLIDAYS_PAGER == USERS_PAGER


def test_pager_selector_builds_a_playwright_selector():
    assert LEAVES_PAGER.selector() == 'button[title="Next page"]'
    assert USERS_PAGER.selector() == 'button[title="Next"]'
