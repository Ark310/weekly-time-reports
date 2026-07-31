from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.replay_samples import SAMPLES, compare


def test_samples_cover_the_weeks_we_have_workbooks_for():
    labels = {s.label for s in SAMPLES}
    assert {"Jan 25 - 31", "Feb 1 - 6"} <= labels
    assert all(s.monday.weekday() == 0 for s in SAMPLES)


def test_compare_reports_nothing_when_the_numbers_agree():
    expected = {"oakes": {"H": 35.63, "M": 8.172}}
    actual = {"oakes": {"H": 35.63, "M": 8.172}}
    assert compare(expected, actual) == []


def test_compare_tolerates_rounding_but_catches_real_differences():
    expected = {"oakes": {"H": 35.63, "M": 8.172}}
    assert compare(expected, {"oakes": {"H": 35.634, "M": 8.1723}}) == []
    diffs = compare(expected, {"oakes": {"H": 30.00, "M": 8.172}})
    assert len(diffs) == 1 and "oakes" in diffs[0] and "H" in diffs[0]


def test_compare_flags_people_present_on_only_one_side():
    diffs = compare({"a": {"H": 1.0}}, {"b": {"H": 1.0}})
    joined = " ".join(diffs)
    assert "a" in joined and "b" in joined


def test_compare_handles_na_on_both_sides():
    assert compare({"slena": {"M": "N/A"}}, {"slena": {"M": "N/A"}}) == []
    assert len(compare({"slena": {"M": "N/A"}}, {"slena": {"M": 3.0}})) == 1
