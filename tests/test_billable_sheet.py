"""The "Billable Review" workbook sheet."""
from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).parent))

from wtr.core.billable_review import Flag
from wtr.report.billable_sheet import SHEET_NAME, write_billable_sheet

FLAGS = [
    Flag("client_owned_ticket", "m.chen01", "77644", 1.42,
         "1.42 h booked to internal work, but this ticket belongs to Fabrikam"),
    Flag("closed_ticket", "m.duarte", "47845", 7.50,
         "7.50 h logged non-billable against a ticket whose status is 'Closed'"),
    Flag("large_entry", "wexlertanaka", "78365", 7.10,
         "a single non-billable entry of 7.10 h on an internal ticket"),
]


def _sheet(flags=FLAGS, note=""):
    wb = Workbook()
    wb.remove(wb.active)
    return write_billable_sheet(wb, flags, note=note)


def _cells(ws):
    return [str(c.value) for row in ws.iter_rows() for c in row if c.value is not None]


def test_the_sheet_is_named_so_a_reader_finds_it():
    assert _sheet().title == SHEET_NAME


def test_every_flag_becomes_a_row_with_person_ticket_and_hours():
    text = " | ".join(_cells(_sheet()))
    for flag in FLAGS:
        assert flag.user in text
        assert flag.ticket in text
    assert "7.5" in text and "1.42" in text


def test_the_signals_are_named_in_plain_english():
    """A reader should not have to know the internal kind strings."""
    text = " | ".join(_cells(_sheet()))
    assert "Large entry on a client's ticket" in text
    assert "Ticket is closed" in text
    assert "client_owned_ticket" not in text


def test_the_ticket_is_written_as_text_not_a_number():
    """Excel right-aligning an id beside real hours invites reading it as one."""
    ws = _sheet()
    tickets = [c.value for row in ws.iter_rows() for c in row
               if isinstance(c.value, str) and c.value in {"77644", "47845", "78365"}]
    assert len(tickets) == 3


def test_the_distinct_total_is_stated_and_is_not_the_sum_of_the_signals():
    """The per-signal totals overlap on purpose -- one entry on a closed, stale,
    client-owned ticket is three rows -- so their sum is not an opportunity total."""
    ws = _sheet()
    text = " | ".join(_cells(ws))
    assert "Distinct hours involved" in text
    values = [c.value for row in ws.iter_rows() for c in row
              if isinstance(c.value, (int, float))]
    assert 16.02 in [round(v, 2) for v in values], values


def test_a_clean_week_still_gets_a_sheet_that_says_so():
    """A sheet that vanishes is indistinguishable from a feature that broke."""
    ws = _sheet(flags=[])
    assert ws.title == SHEET_NAME
    assert any("Nothing flagged" in c for c in _cells(ws))


def test_a_note_explaining_a_skipped_check_is_carried_onto_the_sheet():
    """"Nothing flagged" must never be confused with "we could not look"."""
    ws = _sheet(flags=[], note="No ticket facts were available, so status and age "
                               "checks were skipped.")
    assert any("skipped" in c for c in _cells(ws)), _cells(ws)


def test_the_rows_are_filterable_and_the_header_is_frozen():
    """This is the sheet somebody sorts and filters."""
    ws = _sheet()
    assert ws.auto_filter.ref, "no autofilter, so it cannot be sorted"
    assert ws.freeze_panes, "the header scrolls away without a freeze"


def test_the_sheet_only_appears_in_the_workbook_when_a_review_ran(tmp_path):
    """None means "no review", not "a review that found nothing" -- so a run with
    the review skipped must not imply a clean week."""
    from test_excel_writer import sample_report

    from wtr.report.excel_writer import write_workbook

    plain = tmp_path / "plain.xlsx"
    write_workbook(sample_report(), plain)
    assert SHEET_NAME not in load_workbook(plain).sheetnames

    reviewed = tmp_path / "reviewed.xlsx"
    write_workbook(sample_report(), reviewed, billable_flags=[])
    assert SHEET_NAME in load_workbook(reviewed).sheetnames
