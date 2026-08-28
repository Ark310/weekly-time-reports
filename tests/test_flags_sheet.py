"""The Flags sheet, and the guarantee that it describes the grid it sits beside."""
from __future__ import annotations

from datetime import date

from openpyxl import Workbook, load_workbook

from wtr.core.model import DeptRow, MemberRow, Settings, WeeklyReport
from wtr.core.report_flags import flags_for_report
from wtr.report import brand
from wtr.report.excel_writer import write_general_report, write_workbook
from wtr.report.flags_sheet import SHEET_NAME, write_flags_sheet

S = Settings()
WINDOW = [date(2026, 8, 17 + i) for i in range(6)]


def member(name, average, *, regular=4.86, absent=0.0, history=(None, None, None),
           occurrence=0):
    reported = max(regular - absent, 0.0)
    total = average * reported
    return MemberRow(name, "SQA", {d: total / 5 for d in WINDOW[:5]}, {},
                     total, regular, absent, reported, average,
                     expected_hours=reported * 7.0, history=list(history),
                     occurrence=occurrence)


def report_with(members):
    hours: dict = {}
    for m in members:
        for day, value in m.hours.items():
            hours[day] = hours.get(day, 0.0) + value
    return WeeklyReport(WINDOW, [DeptRow("SQA", hours, sum(hours.values()), members)],
                        S, prior_week_labels=["wk-1", "wk-2", "wk-3"])


def sheet_for(report):
    wb = Workbook()
    wb.remove(wb.active)
    return write_flags_sheet(wb, report)


def text_of(ws) -> str:
    return "\n".join(
        " | ".join("" if c.value is None else str(c.value) for c in row)
        for row in ws.iter_rows(min_row=1, max_row=ws.max_row, max_col=7))


# --- presence and framing --------------------------------------------------

def test_the_workbook_carries_a_flags_sheet_after_the_general_report(tmp_path):
    report = report_with([member("short", 5.0)])
    path = write_workbook(report, tmp_path / "wb.xlsx")
    names = load_workbook(path).sheetnames
    assert names[0] == "General Report"
    assert names[1] == SHEET_NAME, "it explains the grid, so it sits next to it"


def test_the_sheet_is_written_even_on_a_clean_week(tmp_path):
    """A sheet that disappears when there is nothing to report is indistinguishable
    from a feature that broke, so it says "nothing" in words instead."""
    path = write_workbook(report_with([member("fine", 7.8)]), tmp_path / "wb.xlsx")
    ws = load_workbook(path)[SHEET_NAME]
    body = text_of(ws)
    assert "Nothing." in body
    assert "7.00" in body, "the threshold it found nothing against is still stated"


def test_every_row_is_framed_as_a_prompt_not_a_verdict():
    """The framing is load-bearing. On a measured week, four of five apparent
    shortfalls were hours entered on the Friday after the report ran -- the numbers
    were right and the conclusion would have been wrong."""
    ws = sheet_for(report_with([member("short", 5.0)]))
    body = text_of(ws)
    assert "prompt to check, not a conclusion" in body
    assert "after this report ran" in body


# --- content ---------------------------------------------------------------

def test_each_flag_names_the_person_the_column_and_the_reason():
    ws = sheet_for(report_with([member("short", 5.0)]))
    body = text_of(ws)
    assert "short" in body
    assert "Average below the threshold" in body
    assert "5.00 h/day, below the 6.90 red-flag threshold" in body


def test_the_sheet_lists_exactly_the_flags_the_engine_found():
    """One row per highlighted cell. A sheet showing a different number of rows
    than the engine derived is describing a grid that does not exist."""
    report = report_with([member("short", 5.0, history=(6.0, 6.5, None),
                                 occurrence=3),
                          member("fine", 7.9)])
    ws = sheet_for(report)
    expected = flags_for_report(report)

    header_row = next(r for r in range(1, ws.max_row + 1)
                      if ws.cell(row=r, column=1).value == "Signal")
    rows = [r for r in range(header_row + 1, ws.max_row + 1)
            if ws.cell(row=r, column=3).value]
    assert len(rows) == len(expected)
    assert [ws.cell(row=r, column=3).value for r in rows] == [f.user for f in expected]
    assert [ws.cell(row=r, column=5).value for r in rows] == \
        [f.column for f in expected]


def test_the_summary_warns_that_its_counts_overlap():
    """One member below the threshold is highlighted in both O and N, so the counts
    add up to highlights and not to people. Unsaid, the total reads as a headcount
    and overstates the problem."""
    ws = sheet_for(report_with([member("short", 5.0)]))
    body = text_of(ws)
    assert "counts overlap" in body
    assert "not to people" in body


def test_the_legend_covers_every_rule_the_grid_applies():
    ws = sheet_for(report_with([member("short", 5.0)]))
    body = text_of(ws)
    for where in ("Column O", "Column N", "Column T", "Columns Q, R, S"):
        assert where in body, where
    assert "leave marker" in body, "the day-column highlight is unexplained"


def test_the_legend_quotes_the_live_thresholds_not_fixed_ones():
    """A legend saying 6.90 while the sheet flagged at 6.50 is worse than none.

    Both edges are settings, so both must appear as configured -- and the red edge
    is the setting ITSELF, not the setting minus a constant. An earlier version
    derived it, so an operator who set 6.50 got a legend quoting 6.40.
    """
    strict = WeeklyReport(WINDOW, [DeptRow("SQA", {}, 0.0, [member("m", 5.0)])],
                          Settings(red_threshold=6.5, standard_hours=7.25))
    body = text_of(sheet_for(strict))
    assert "6.50" in body, "the red edge must be the setting itself"
    assert "7.25" in body, "the amber edge must be the standard day"
    assert "6.40" not in body, "the red edge is no longer derived"


def test_the_leave_marker_row_says_it_is_not_a_flag():
    """Approved leave is a highlight, not a finding. Listed without that caveat it
    reads as five more people to ask about."""
    ws = sheet_for(report_with([member("short", 5.0)]))
    row = next(r for r in range(1, ws.max_row + 1)
               if "leave marker" in str(ws.cell(row=r, column=3).value or ""))
    assert "Not a flag" in str(ws.cell(row=row, column=4).value)


# --- the guarantee that matters --------------------------------------------

def test_every_flag_severity_matches_the_colour_the_grid_actually_paints():
    """The one thing this sheet must never do is name a colour the cell does not have.

    It happened during development: the prior-week columns were described as amber
    here while the grid painted them red with red_rule(). So this reads the REAL
    conditional formatting off a rendered General Report, resolves the fill each
    column would get, and compares it against the severity the flag claims.
    """
    report = report_with([member("short", 5.0, history=(6.0, 6.5, 6.9),
                                 occurrence=3),
                          member("near", 6.95)])
    wb = Workbook()
    wb.remove(wb.active)
    grid = write_general_report(wb, report)

    fills = {brand.RED_BG: "red", brand.AMBER_BG: "amber",
             "FFFF8A8A": "red"}          # strong red, the T-column escalation

    def painted(column: str, row: int, value: float) -> set[str]:
        """Severities the grid's own rules would give this cell."""
        found = set()
        for block in grid.conditional_formatting:
            covers = any(rng.min_col <= _index(column) <= rng.max_col
                         and rng.min_row <= row <= rng.max_row
                         for rng in block.sqref.ranges)
            if not covers:
                continue
            for rule in sorted(block.rules, key=lambda r: r.priority):
                limit = float(rule.formula[0])
                hit = (value < limit if rule.operator == "lessThan"
                       else value > limit)
                if hit:
                    found.add(fills[rule.dxf.fill.fgColor.rgb])
                    if rule.stopIfTrue:
                        break
        return found

    member_rows = {grid.cell(row=r, column=1).value: r
                   for r in range(3, grid.max_row + 1)
                   if grid.cell(row=r, column=9).value is not None}

    checked = 0
    for flag in flags_for_report(report):
        row = member_rows[flag.user]
        severities = painted(flag.column, row, flag.value)
        assert severities, \
            f"{flag.user} {flag.column}: the flag claims a highlight the grid " \
            f"does not paint at all"
        assert flag.severity in severities, \
            f"{flag.user} {flag.column}: flag says {flag.severity}, grid paints " \
            f"{severities}"
        checked += 1
    assert checked >= 6, f"only {checked} flags exercised; the fixture is too thin"


def _index(letter: str) -> int:
    from openpyxl.utils import column_index_from_string
    return column_index_from_string(letter)
