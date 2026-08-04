from __future__ import annotations

from datetime import date

import pytest

from wtr.portal.leaves import parse_leave_rows, parse_portal_date

HEADERS = ["ID", "Type", "From Date", "To Date", "User", "Actions"]
ROWS = [
    ["897", "Leave", "7/24/2026", "7/24/2026", "brennan.morgan", ""],
    ["895", "Leave", "7/27/2026", "8/7/2026", "quinlan", ""],
    ["894", "Half Day", "7/20/2026", "7/20/2026", "oakes", ""],
    ["880", "Sick", "6/2/2026", "6/3/2026", "tremont", ""],
]


def test_parse_portal_date_reads_the_m_d_yyyy_format():
    assert parse_portal_date("7/24/2026") == date(2026, 7, 24)
    assert parse_portal_date("12/1/2026") == date(2026, 12, 1)


def test_parse_portal_date_rejects_junk():
    with pytest.raises(ValueError):
        parse_portal_date("2026-07-24")


def test_all_three_leave_types_parse():
    records, devs = parse_leave_rows(ROWS, HEADERS)
    assert devs == []
    # Checking the type *set* alone would still pass if one of the two
    # "Leave" rows were silently dropped instead of parsed -- the set
    # would look identical. Pin the count too, so a silent drop shows up.
    assert len(records) == len(ROWS)
    assert sorted({r.leave_type for r in records}) == ["Half Day", "Leave", "Sick"]


def test_a_multi_day_range_crossing_a_month_is_preserved():
    """quinlan's real record runs 7/27 to 8/7 -- the engine expands it per day."""
    records, _ = parse_leave_rows(ROWS, HEADERS)
    quinlan = next(r for r in records if r.user == "quinlan")
    assert quinlan.from_date == date(2026, 7, 27)
    assert quinlan.to_date == date(2026, 8, 7)


def test_the_user_column_is_the_portal_username():
    """Same key as the ledger's UserName, so no full-name mapping is needed."""
    records, _ = parse_leave_rows(ROWS, HEADERS)
    assert "brennan.morgan" in {r.user for r in records}


def test_an_unparseable_date_is_flagged_and_the_row_skipped():
    bad = ROWS + [["999", "Leave", "not-a-date", "7/1/2026", "xavier", ""]]
    records, devs = parse_leave_rows(bad, HEADERS)
    # Pin the count of good rows explicitly -- otherwise a bug that silently
    # drops one of the *original* four rows (instead of just skipping the
    # bad one) would still leave "xavier" out and could still leave exactly
    # one deviation, and this test would not notice.
    assert len(records) == len(ROWS)
    assert "xavier" not in {r.user for r in records}
    assert [d.kind for d in devs] == ["bad_leave_date"]


def test_a_blank_user_is_flagged_and_the_row_skipped():
    bad = ROWS + [["998", "Leave", "7/1/2026", "7/1/2026", "", ""]]
    records, devs = parse_leave_rows(bad, HEADERS)
    assert len(records) == 4
    assert [d.kind for d in devs] == ["missing_leave_user"]


def test_columns_are_read_by_name_so_a_reordered_table_still_parses():
    """The only guard that positional reads have not crept in.

    From Date and To Date are deliberately given *different* values here
    (7/20 and 7/21) -- if they were equal, a bug that swapped which header
    name feeds `from_date` vs. `to_date` would still pass. ID, Type, and
    User are each moved to a different column position and each checked
    against a distinct expected value, so a purely positional read (one
    that ignores `headers` and assumes the canonical column order) would
    fail this test rather than pass it by accident.
    """
    reordered_headers = ["User", "To Date", "From Date", "Type", "ID", "Actions"]
    reordered = [["oakes", "7/21/2026", "7/20/2026", "Half Day", "894", ""]]
    records, devs = parse_leave_rows(reordered, reordered_headers)
    assert devs == []
    assert len(records) == 1
    record = records[0]
    assert record.user == "oakes"
    assert record.leave_type == "Half Day"
    assert record.from_date == date(2026, 7, 20)
    assert record.to_date == date(2026, 7, 21)
