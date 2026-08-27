"""The running holiday history: additive, corruption-tolerant, never fatal."""
from __future__ import annotations

import json
from datetime import date

from wtr.core.model import CalendarEntry
from wtr.store import holidays as store


def holiday(name: str, day: date, location: str = "Karachi") -> CalendarEntry:
    return CalendarEntry(name=name, entry_type="Holiday", day=day, location=location)


def test_a_missing_file_reads_as_an_empty_history(tmp_path):
    assert store.load(tmp_path / "nope.json") == []


def test_recorded_holidays_come_back(tmp_path):
    path = tmp_path / "h.json"
    store.record([holiday("Eid al-Fitr", date(2026, 3, 20))], path)
    loaded = store.load(path)
    assert [(e.name, e.day.isoformat(), e.location) for e in loaded] == \
        [("Eid al-Fitr", "2026-03-20", "Karachi")]


def test_a_holiday_that_vanished_from_the_portal_stays_in_the_history(tmp_path):
    """The whole reason this file exists.

    The Holidays page only answers "what is on it now". A holiday that has dropped
    off it still explains a Regular Days figure on a report somebody may still be
    reading, so a later run that no longer sees it must not remove it.
    """
    path = tmp_path / "h.json"
    store.record([holiday("Eid al-Fitr", date(2026, 3, 20)),
                  holiday("Independence Day", date(2026, 8, 14))], path)

    remaining = store.record([holiday("Independence Day", date(2026, 8, 14))], path)

    assert [e.name for e in remaining] == ["Eid al-Fitr", "Independence Day"]
    assert [e.name for e in store.load(path)] == ["Eid al-Fitr", "Independence Day"]


def test_the_same_holiday_recorded_twice_is_stored_once(tmp_path):
    path = tmp_path / "h.json"
    store.record([holiday("Labour Day", date(2026, 9, 7))], path)
    merged = store.record([holiday("Labour Day", date(2026, 9, 7))], path)
    assert len(merged) == 1


def test_one_date_can_carry_a_holiday_per_location(tmp_path):
    """Simcoe Day is Onshore-only, and that detail is exactly what gets lost.

    Keyed on (date, name, location) rather than the date alone, so two locations
    observing different holidays on one day are both kept.
    """
    path = tmp_path / "h.json"
    merged = store.record([
        holiday("Simcoe Day", date(2026, 8, 3), "Onshore"),
        holiday("Some Karachi Holiday", date(2026, 8, 3), "Karachi"),
    ], path)
    assert len(merged) == 2
    assert {e.location for e in merged} == {"Onshore", "Karachi"}


def test_a_working_day_entry_is_not_filed_as_a_holiday(tmp_path):
    """"Working Day" is the portal's OPPOSITE signal -- a Saturday that counts.

    Filing one here would show it in a list of public holidays, which says the
    inverse of what the entry means.
    """
    path = tmp_path / "h.json"
    merged = store.record([
        CalendarEntry("Recovered Saturday", "Working Day", date(2026, 8, 8), "Karachi"),
        holiday("Independence Day", date(2026, 8, 14)),
    ], path)
    assert [e.name for e in merged] == ["Independence Day"]


def test_a_corrupt_file_reads_as_empty_rather_than_raising(tmp_path):
    path = tmp_path / "h.json"
    path.write_text("{not json", encoding="utf-8")
    assert store.load(path) == []


def test_one_malformed_row_does_not_discard_the_rest(tmp_path):
    """A hand edit or a half-written file must cost that row, not the file.

    Raising here would take the Rules tab down over a convenience history.
    """
    path = tmp_path / "h.json"
    path.write_text(json.dumps({"holidays": [
        {"day": "not-a-date", "name": "Broken", "location": "Karachi"},
        {"name": "No day at all", "location": "Karachi"},
        "not even an object",
        {"day": "2026-08-14", "name": "Independence Day", "location": "Karachi"},
    ]}), encoding="utf-8")
    assert [e.name for e in store.load(path)] == ["Independence Day"]


def test_an_unwritable_target_does_not_raise(tmp_path):
    """A locked or read-only home must never be why a week's report fails.

    The history is a convenience beside the report; the report is the point.
    """
    path = tmp_path / "dir-in-the-way"
    path.mkdir()
    merged = store.record([holiday("Labour Day", date(2026, 9, 7))], path)
    assert [e.name for e in merged] == ["Labour Day"], \
        "the merge result is still returned even though it could not be saved"


def test_nearest_spans_both_sides_of_today():
    """"Why was last week short" needs the holiday that just passed.

    An upcoming-only list answers "what should I plan around" and silently drops
    the question somebody actually has while reading a report.
    """
    entries = [holiday("Long past", date(2026, 1, 1)),
               holiday("Just gone", date(2026, 8, 14)),
               holiday("Soon", date(2026, 9, 7)),
               holiday("Far off", date(2027, 6, 1))]
    picked = store.nearest(entries, date(2026, 8, 27), limit=2)
    assert [e.name for e in picked] == ["Just gone", "Soon"]


def test_nearest_returns_them_in_date_order_not_distance_order():
    entries = [holiday("Soon", date(2026, 9, 7)),
               holiday("Just gone", date(2026, 8, 14))]
    picked = store.nearest(entries, date(2026, 8, 27))
    assert [e.day for e in picked] == [date(2026, 8, 14), date(2026, 9, 7)]


def test_nearest_of_nothing_is_nothing():
    assert store.nearest([], date(2026, 8, 27)) == []


def test_the_default_path_lives_under_the_contoso_folder():
    assert store.holidays_path().name == "wtr_holidays.json"
    assert store.holidays_path().parent.name == ".contoso"
