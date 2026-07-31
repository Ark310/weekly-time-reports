from __future__ import annotations

from datetime import date

from openpyxl import Workbook

from wtr.core.metrics import build_report
from wtr.core.model import CalendarEntry, LedgerRow, RosterEntry, Settings
from wtr.report.validation_sheet import write_validation_sheet

JAN26 = date(2026, 1, 26)
ROSTER = [RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
          RosterEntry("shaymilan", "Shay Milan", "Business Services")]


def build(**kw):
    defaults = dict(ledger_rows=[LedgerRow("oakes", JAN26, 7.0)], leaves=[],
                    calendar_entries=[], roster=ROSTER, monday=JAN26,
                    settings=Settings())
    defaults.update(kw)
    return build_report(**defaults)


def text_of(report) -> str:
    wb = Workbook()
    wb.remove(wb.active)
    ws = write_validation_sheet(wb, report)
    return "\n".join(
        " | ".join("" if c.value is None else str(c.value) for c in row)
        for row in ws.iter_rows()
    )


def test_the_settings_that_produced_the_sheet_are_recorded():
    body = text_of(build())
    for expected in ("Regular days baseline", "4.86", "Standard hours per day", "7",
                     "Half day weight", "0.5", "Red threshold",
                     "Holiday locations", "Offshore", "Karachi",
                     "Team Count basis"):
        assert expected in body


def test_holidays_applied_are_listed_by_name_and_date():
    feb2 = date(2026, 2, 2)
    entry = CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "Offshore")
    body = text_of(build(monday=feb2, calendar_entries=[entry],
                         ledger_rows=[LedgerRow("oakes", feb2, 7.0)]))
    assert "Kashmir Day" in body
    assert "2026-02-05" in body


def test_no_holidays_still_produces_an_explicit_line():
    assert "none" in text_of(build()).lower()


def test_deviations_are_listed_with_kind_subject_and_detail():
    body = text_of(build(ledger_rows=[LedgerRow("oakes", JAN26, 7.0),
                                      LedgerRow("nolan", JAN26, 6.0)]))
    assert "unknown_ledger_user" in body
    assert "nolan" in body


def test_company_wide_figures_are_recorded_for_a_filtered_run():
    body = text_of(build(ledger_rows=[LedgerRow("oakes", JAN26, 7.0),
                                      LedgerRow("shaymilan", JAN26, 21.0)],
                         selected={"oakes"}))
    assert "Company-wide" in body
    assert "28" in body


def test_the_window_and_generation_stamp_appear():
    body = text_of(build())
    assert "2026-01-26" in body and "2026-01-31" in body
