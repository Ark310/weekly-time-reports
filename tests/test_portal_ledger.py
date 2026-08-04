from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from wtr.portal.ledger import (
    REPORT_LAST_YEAR, REPORT_YTD, needs_last_year, parse_ledger_csv,
)

FIXTURE = Path(__file__).parent / "fixtures" / "portal" / "ledger_export.csv"


def test_parse_reads_the_real_export_header_by_name():
    rows, devs = parse_ledger_csv(FIXTURE)
    users = sorted(r.user for r in rows)
    assert users == ["dallas.brooks", "tremont", "xavier", "yardley"]


def test_parse_converts_the_iso_task_date():
    rows, _ = parse_ledger_csv(FIXTURE)
    dallas = next(r for r in rows if r.user == "dallas.brooks")
    assert dallas.day == date(2026, 1, 26)
    assert dallas.duration == pytest.approx(5.48)


def test_a_literal_null_duration_is_flagged_and_counted_as_zero():
    """The February export really does contain the string 'null' in DURATION.
    It must be visible, not silently become a zero."""
    rows, devs = parse_ledger_csv(FIXTURE)
    tremont = next(r for r in rows if r.user == "tremont")
    assert tremont.duration == pytest.approx(0.0)
    assert any(d.kind == "bad_duration" and "tremont" in d.subject for d in devs)


def test_parse_returns_the_raw_records_for_the_export_sheet():
    """The workbook keeps the raw rows for traceability, so the parser must
    surface them, not just the typed LedgerRows."""
    from wtr.portal.ledger import read_raw_records
    records = read_raw_records(FIXTURE)
    assert len(records) == 4
    assert records[0]["UserName"] == "dallas.brooks"
    assert "DURATION" in records[0]


def test_columns_are_read_by_name_so_a_reordered_export_still_parses(tmp_path):
    """The only guard that read_raw_records has not grown a positional read.

    csv.DictReader already keys by header name, but real exports have shown
    14, 16 and 18 columns with different extra fields (Department, Team_Lead,
    Column1), so this pins the behaviour with a header order that differs
    from the canonical export. UserName, TASK_DATE and DURATION are moved to
    different positions than the canonical header AND given values that are
    exactly what a canonical-order positional read would put in Client,
    SupportCategory and TASK_DATE respectively -- so a regression to reading
    by position produces a bad_task_date deviation and drops the row instead
    of accidentally passing. Verified live: temporarily rewriting
    read_raw_records to zip a hardcoded canonical header against csv.reader
    rows made this test fail (0 rows, one bad_task_date deviation) before the
    change was reverted.
    """
    header = ("UserName,TASK_DATE,DURATION,Client,SupportId,TfsId,SupportDesc,"
              "TimeDesc,SupportCategory,TimeTask,BILLABLE,DONOT_BILL,ID,"
              "AssignedTo,CSQAOwner,CategoryBillable")
    row = ("xavier,2026-01-31T00:00:00,4.5,Woodgrove Bank,68157,13930,Payment gateway config,"
           "Coding,Config Script,Coding,YES,False,487018,xavier,fenwick,False")
    path = tmp_path / "reordered.csv"
    path.write_text(header + "\n" + row + "\n", encoding="utf-8-sig")

    rows, devs = parse_ledger_csv(path)
    assert devs == []
    assert len(rows) == 1
    assert rows[0].user == "xavier"
    assert rows[0].day == date(2026, 1, 31)
    assert rows[0].duration == pytest.approx(4.5)


def test_needs_last_year_only_when_the_four_week_window_crosses_january():
    # Mon 26 Jan 2026: prior windows reach 5 Jan — all within the same year.
    assert needs_last_year(date(2026, 1, 26)) is False
    # Mon 12 Jan 2026: three prior windows reach 22 Dec 2025.
    assert needs_last_year(date(2026, 1, 12)) is True
    # Mon 5 Jan 2026: prior windows are entirely in 2025.
    assert needs_last_year(date(2026, 1, 5)) is True
    # Mid-year: never.
    assert needs_last_year(date(2026, 7, 6)) is False


def test_the_two_report_names_are_the_ones_recon_recorded():
    assert REPORT_YTD == "Time Ledger Review (YTD)"
    assert REPORT_LAST_YEAR == "Time Ledger Review (Last Year)"
