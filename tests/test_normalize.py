from __future__ import annotations

from datetime import date

import pytest

from wtr.core.model import RosterEntry
from wtr.core.normalize import (
    build_alias_map, parse_duration, parse_task_date, resolve_user, rows_from_dicts,
)


def test_parse_task_date_handles_the_portal_iso_string():
    assert parse_task_date("2026-01-31T00:00:00") == date(2026, 1, 31)
    assert parse_task_date("2026-01-31") == date(2026, 1, 31)
    assert parse_task_date(" 2026-01-31T00:00:00 ") == date(2026, 1, 31)


def test_parse_task_date_rejects_junk():
    for bad in ("", "   ", "not-a-date", "31/01/2026"):
        with pytest.raises(ValueError):
            parse_task_date(bad)


def test_parse_duration_coerces_and_reports_failure():
    assert parse_duration("7.07") == pytest.approx(7.07)
    assert parse_duration(4.5) == pytest.approx(4.5)
    assert parse_duration("") is None
    assert parse_duration(None) is None
    assert parse_duration("n/a") is None


def test_alias_map_resolves_renames_case_insensitively():
    roster = [
        RosterEntry("A.Patel", "Duarte Patel", "CSQA", aliases=("Duarte.Patel",)),
        RosterEntry("moretti", "Moretti Zion", "Development"),
    ]
    amap = build_alias_map(roster)
    assert resolve_user("A.Patel", amap) == "A.Patel"
    assert resolve_user("Duarte.Patel", amap) == "A.Patel"   # the proven rename
    assert resolve_user("duarte.patel", amap) == "A.Patel"   # casing varies in exports
    assert resolve_user("MORETTI", amap) == "moretti"
    assert resolve_user("nolan", amap) is None              # genuinely unknown


def test_rows_from_dicts_reads_by_header_name_and_flags_bad_durations():
    records = [
        {"UserName": "moretti", "DURATION": "7.07", "TASK_DATE": "2026-01-26T00:00:00",
         "Client": "Tailspin Toys", "BILLABLE": "YES"},
        {"UserName": "yardley", "DURATION": "oops", "TASK_DATE": "2026-01-26T00:00:00"},
        {"UserName": "", "DURATION": "5", "TASK_DATE": "2026-01-26T00:00:00"},
        {"UserName": "yardley", "DURATION": "2", "TASK_DATE": ""},
    ]
    rows, devs = rows_from_dicts(records)

    assert [r.user for r in rows] == ["moretti", "yardley"]
    assert [r.duration for r in rows] == pytest.approx([7.07, 0.0])
    kinds = sorted(d.kind for d in devs)
    assert kinds == ["bad_duration", "bad_task_date", "missing_user"]


def test_rows_from_dicts_tolerates_the_stray_quote_header_variant():
    """Historical exports carried `Client"`; the portal emits clean `Client`. Neither
    is required, and an extra column must not break the read."""
    records = [{'Client"': "Tailspin Toys", "UserName": "xavier", "DURATION": "8",
                "TASK_DATE": "2026-01-27T00:00:00", "Team_Lead": "wynn"}]
    rows, devs = rows_from_dicts(records)
    assert devs == []
    assert rows[0].user == "xavier" and rows[0].duration == pytest.approx(8.0)


def test_rows_from_dicts_raises_when_a_required_column_is_absent():
    with pytest.raises(KeyError, match="DURATION"):
        rows_from_dicts([{"UserName": "xavier", "TASK_DATE": "2026-01-27T00:00:00"}])


def test_rows_from_dicts_flags_an_empty_export_instead_of_going_silent():
    """0 records must not quietly produce a sheet of plausible zeros for every
    roster member — the required-column check lives inside the record loop
    and never runs when there are no records."""
    rows, devs = rows_from_dicts([])
    assert rows == []
    assert len(devs) == 1
    assert devs[0].kind == "empty_export"
