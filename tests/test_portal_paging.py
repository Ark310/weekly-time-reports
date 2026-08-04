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


def test_the_three_observed_pagers_differ_as_recon_recorded():
    """Leaves pages by aria-label, users by title. Not interchangeable."""
    assert LEAVES_PAGER == PagerSelectors(next_label="Next page", by="aria-label")
    assert USERS_PAGER == PagerSelectors(next_label="Next", by="title")
    assert HOLIDAYS_PAGER.by in {"aria-label", "title"}


def test_pager_selector_builds_a_playwright_selector():
    assert LEAVES_PAGER.selector() == 'button[aria-label="Next page"]'
    assert USERS_PAGER.selector() == 'button[title="Next"]'
