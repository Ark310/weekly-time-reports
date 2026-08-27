"""The department lookup's classification rules — the whole risk surface of the write."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.fetch_departments import PortalDetail, classify
from wtr.core.model import RosterEntry


def member(username, department="", included=True):
    return RosterEntry(username, username, department, (), included)


def detail(username, department, active=True, team="", location="Offshore"):
    return PortalDetail(username, department, team, location, active, "1")


def test_a_matching_department_is_not_a_change():
    changed, matched, blank, missing = classify(
        [member("moretti", "Development")],
        {"moretti": detail("moretti", "Development")}, ["moretti"])
    assert matched == ["moretti"]
    assert changed == [] and blank == [] and missing == []


def test_a_different_department_is_proposed_as_a_change():
    changed, _matched, _blank, _missing = classify(
        [member("moretti", "SQA")],
        {"moretti": detail("moretti", "Development")}, ["moretti"])
    assert changed == [("moretti", "SQA", "Development")]


def test_a_blank_portal_department_never_overwrites_the_roster():
    """Measured on real data: `oakes` has no Department set on the portal while the
    roster correctly has him in Business Services.

    That roster value came from the Department column of the sample export sheets,
    which is a better source than an unfilled form field. Copying the blank across
    would drop a member out of their team's totals -- silently, because a blank
    department still renders as a row.
    """
    changed, matched, blank, _missing = classify(
        [member("oakes", "Business Services")],
        {"oakes": detail("oakes", "")}, ["oakes"])
    assert changed == []
    assert matched == []
    assert blank == [("oakes", "Business Services")]


def test_a_blank_on_both_sides_is_still_reported_rather_than_silently_skipped():
    """Somebody with no department anywhere is a real gap worth naming: they land
    in a "(no department)" group and their hours roll up nowhere sensible."""
    _changed, _matched, blank, _missing = classify(
        [member("newjoiner", "")],
        {"newjoiner": detail("newjoiner", "")}, ["newjoiner"])
    assert blank == [("newjoiner", "")]


def test_the_placeholder_text_is_never_treated_as_a_department():
    """The control is a button, not a <select>, and its placeholder reads
    "Select Department". Writing that string in would give somebody a department
    named after a form prompt."""
    changed, _matched, _blank, _missing = classify(
        [member("oakes", "Business Services")],
        {"oakes": detail("oakes", "")}, ["oakes"])
    assert changed == []


def test_a_user_whose_page_could_not_be_read_is_reported_not_assumed():
    _changed, _matched, _blank, missing = classify(
        [member("ghost", "SQA")], {}, ["ghost"])
    assert missing == ["ghost"]


def test_only_the_members_looked_up_are_considered():
    """A member not in `looked_up` must not appear anywhere in the result.

    The script only looks up SELECTED members; an excluded one turning up in the
    change list would mean the write reached past its own scope.
    """
    changed, matched, blank, missing = classify(
        [member("moretti", "Development"), member("excluded", "SQA", included=False)],
        {"moretti": detail("moretti", "Development")}, ["moretti"])
    assert "excluded" not in {u for u, *_ in changed}
    assert "excluded" not in matched
    assert "excluded" not in {u for u, *_ in blank}
    assert "excluded" not in missing


def test_an_inactive_user_still_has_their_department_read():
    """Being deactivated does not make their department wrong, and their historical
    hours still count. Deciding what to do about the deactivation is separate."""
    changed, _matched, _blank, _missing = classify(
        [member("leaver", "SQA")],
        {"leaver": detail("leaver", "Deployment", active=False)}, ["leaver"])
    assert changed == [("leaver", "SQA", "Deployment")]


def test_a_case_difference_counts_as_a_change():
    """Department feeds grouping and sorting, so "development" and "Development"
    are two departments on the sheet. Better to surface it than to normalise it
    quietly and hide a real inconsistency on the portal."""
    changed, _matched, _blank, _missing = classify(
        [member("moretti", "Development")],
        {"moretti": detail("moretti", "development")}, ["moretti"])
    assert changed == [("moretti", "Development", "development")]
