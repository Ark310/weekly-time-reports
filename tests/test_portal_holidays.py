from __future__ import annotations

from datetime import date

from wtr.portal.holidays import parse_calendar_rows

HEADERS = ["Id", "Name", "Type", "Date", "Location", "Actions"]
ROWS = [
    ["56", "Kashmir Day", "Holiday", "2/5/2026", "Offshore", ""],
    ["65", "14th August", "Holiday", "8/14/2026", "Offshore", ""],
    ["12", "Saturday overtime November", "Working Day", "11/16/2019", "Karachi", ""],
    ["41", "jhkhjkhjk4", "Holiday", "12/11/2025", "Onshore", ""],
]


def test_all_four_rows_parse_including_the_junk_one():
    """The junk row is NOT filtered here -- the engine's location filter handles
    it and reports it, so the adapter must not silently drop data."""
    entries, devs = parse_calendar_rows(ROWS, HEADERS)
    assert devs == []
    assert len(entries) == 4
    assert "jhkhjkhjk4" in {e.name for e in entries}


def test_both_entry_types_are_preserved_verbatim():
    entries, _ = parse_calendar_rows(ROWS, HEADERS)
    # Pin the count too -- checking the type *set* alone would still pass if
    # one of the two "Working Day" rows were silently dropped instead of
    # parsed, since the set would look identical.
    assert len(entries) == len(ROWS)
    assert sorted({e.entry_type for e in entries}) == ["Holiday", "Working Day"]


def test_all_three_locations_are_preserved_verbatim():
    """Case must be preserved exactly -- the engine matches location exactly and
    reports a mismatch rather than guessing."""
    entries, _ = parse_calendar_rows(ROWS, HEADERS)
    assert len(entries) == len(ROWS)
    assert sorted({e.location for e in entries}) == ["Karachi", "Offshore", "Onshore"]


def test_kashmir_day_parses_to_the_date_that_makes_regular_days_3_86():
    entries, _ = parse_calendar_rows(ROWS, HEADERS)
    kashmir = next(e for e in entries if e.name == "Kashmir Day")
    assert kashmir.day == date(2026, 2, 5)


def test_a_bad_date_is_flagged_and_the_row_skipped():
    bad = ROWS + [["99", "Broken", "Holiday", "not-a-date", "Offshore", ""]]
    entries, devs = parse_calendar_rows(bad, HEADERS)
    # Pin the count of good rows explicitly -- otherwise a bug that silently
    # drops one of the *original* four rows (instead of just skipping the
    # bad one) would still leave "Broken" out and could still leave exactly
    # one deviation, and this test would not notice.
    assert len(entries) == len(ROWS)
    assert "Broken" not in {e.name for e in entries}
    assert [d.kind for d in devs] == ["bad_calendar_date"]


def test_columns_are_read_by_name():
    """The only guard that positional reads have not crept in.

    Every one of the five real columns is moved to a different position than
    its canonical Id/Name/Type/Date/Location order, and all five values are
    distinct strings (Type is "Working Day", Location is "Karachi" -- not
    interchangeable). A purely positional read would land Actions' blank
    string on the Date column, raising a deviation instead of a clean parse;
    a partial bug that only swaps two same-shaped fields (e.g. Type and
    Location) would still be caught because each field is asserted against
    its own distinct expected value, not just checked as a member of a set.
    """
    reordered_headers = ["Name", "Location", "Date", "Actions", "Type", "Id"]
    reordered = [["Eid ul Fitr", "Karachi", "3/20/2026", "", "Working Day", "77"]]
    entries, devs = parse_calendar_rows(reordered, reordered_headers)
    assert devs == []
    assert len(entries) == 1
    entry = entries[0]
    assert entry.name == "Eid ul Fitr"
    assert entry.entry_type == "Working Day"
    assert entry.day == date(2026, 3, 20)
    assert entry.location == "Karachi"
