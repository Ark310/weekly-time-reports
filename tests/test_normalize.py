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
         "Client": "ClientA", "BILLABLE": "YES"},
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
    records = [{'Client"': "ClientA", "UserName": "xavier", "DURATION": "8",
                "TASK_DATE": "2026-01-27T00:00:00", "Team_Lead": "wynn",
                # Present because the real export always carries it; its absence
                # is a separate, deliberately-reported condition and is not what
                # this test is about.
                "BILLABLE": "YES"}]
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


# --- billable ------------------------------------------------------------

def _billable_rec(**kw):
    rec = {"UserName": "a", "DURATION": "4.0", "TASK_DATE": "2026-01-26T00:00:00",
           "BILLABLE": "YES"}
    rec.update(kw)
    return rec


def test_billable_yes_and_no_are_parsed_case_insensitively():
    """Observed values on a real 38,659-row export are exactly YES and NO."""
    rows, devs = rows_from_dicts([_billable_rec(BILLABLE="YES"),
                                  _billable_rec(BILLABLE="no"),
                                  _billable_rec(BILLABLE=" Yes ")])
    assert [r.billable for r in rows] == [True, False, True]
    assert devs == []


def test_an_unrecognised_billable_value_defaults_to_non_billable_and_is_flagged():
    """Guessing billable would inflate a figure someone may bill against, so the
    conservative side is the only safe default -- but it must not be silent."""
    rows, devs = rows_from_dicts([_billable_rec(BILLABLE="maybe")])
    assert rows[0].billable is False
    assert [d.kind for d in devs] == ["bad_billable"]
    assert "maybe" in devs[0].detail


def test_a_blank_billable_value_is_flagged_not_assumed():
    rows, devs = rows_from_dicts([_billable_rec(BILLABLE="")])
    assert rows[0].billable is False
    assert [d.kind for d in devs] == ["bad_billable"]


def test_a_missing_billable_column_is_reported_once_not_per_row():
    """Exports have carried 14, 16 and 18 columns, so an older variant may lack
    it. Flagging all 38,659 rows would bury every real finding."""
    records = [{"UserName": f"u{i}", "DURATION": "4.0",
                "TASK_DATE": "2026-01-26T00:00:00"} for i in range(50)]
    rows, devs = rows_from_dicts(records)
    assert len(rows) == 50
    assert all(r.billable is False for r in rows)
    assert [d.kind for d in devs] == ["missing_billable_column"]


def test_donot_bill_is_ignored_even_when_present():
    """It is empty on all 38,659 rows of a real export, so it must never be
    treated as authoritative."""
    rows, _ = rows_from_dicts([_billable_rec(BILLABLE="YES", DONOT_BILL="True")])
    assert rows[0].billable is True


def test_category_billable_does_not_override_billable():
    """CategoryBillable disagrees with BILLABLE on 1,158 rows and looks like a
    category default; BILLABLE is the per-entry truth."""
    rows, _ = rows_from_dicts([_billable_rec(BILLABLE="NO", CategoryBillable="true")])
    assert rows[0].billable is False
