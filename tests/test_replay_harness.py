from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.replay_samples import (
    SAMPLE_ROOT, SAMPLES, audit_department_formulas, audit_department_rollup, compare,
)


def test_samples_cover_the_weeks_we_have_workbooks_for():
    """Every workbook under Sample Output with its own General-Report-style
    sheet should have a SampleWeek — otherwise that evidence just sits unused.
    Structural, not a fixed list of filenames: 'General Report-style' means a
    sheet name SAMPLES itself already relies on (so this test's bar rises
    automatically if a future SampleWeek introduces a new sheet-name style).
    """
    known_sheet_names = {s.sheet for s in SAMPLES}
    registered = {s.workbook.resolve() for s in SAMPLES}

    # Hand-edited LAYOUT SPECS, not samples of produced output. The replay harness
    # reads fixed column letters (column 13 = the average), and this workbook moves
    # the average to O to make room for "Actual Hours put in this Week" and
    # "Difference" -- so replaying it would compare the wrong column and report a
    # difference that is really a layout change. It becomes a SampleWeek once the
    # harness reads columns by header name instead of by letter.
    layout_specs = {
        (SAMPLE_ROOT / "Contoso Time Ledger 08-17 to 08-22 with Edits and "
                       "New Columns.xlsx").resolve(),
    }

    candidates: set[Path] = set()
    for path in SAMPLE_ROOT.rglob("*.xlsx"):
        try:
            wb = load_workbook(path, read_only=True)
        except PermissionError:
            continue        # locked by Excel/OneDrive — can't inspect, can't require either
        if set(wb.sheetnames) & known_sheet_names:
            candidates.add(path.resolve())
        wb.close()

    missing = candidates - registered - layout_specs
    assert not missing, \
        f"workbook(s) with a General-Report-style sheet but no SampleWeek: {missing}"
    assert all(s.monday.weekday() == 0 for s in SAMPLES)


def test_compare_reports_nothing_when_the_numbers_agree():
    expected = {"oakes": {"H": 35.63, "Average": 8.172}}
    actual = {"oakes": {"H": 35.63, "Average": 8.172}}
    assert compare(expected, actual) == []


def test_compare_tolerates_rounding_but_catches_real_differences():
    expected = {"oakes": {"H": 35.63, "Average": 8.172}}
    assert compare(expected, {"oakes": {"H": 35.634, "Average": 8.1723}}) == []
    diffs = compare(expected, {"oakes": {"H": 30.00, "Average": 8.172}})
    assert len(diffs) == 1 and "oakes" in diffs[0] and "H" in diffs[0]


def test_compare_flags_people_present_on_only_one_side():
    diffs = compare({"a": {"H": 1.0}}, {"b": {"H": 1.0}})
    joined = " ".join(diffs)
    assert "a" in joined and "b" in joined


def test_compare_handles_na_on_both_sides():
    assert compare({"slena": {"Average": "N/A"}}, {"slena": {"Average": "N/A"}}) == []
    assert len(compare({"slena": {"Average": "N/A"}}, {"slena": {"Average": 3.0}})) == 1


# ------------------------------------------------------- audit_department_formulas

def _mock_general_report(tmp_path, rows: list[dict]) -> Path:
    """Build a minimal xlsx with rows placed at column A (label), M, N and T —
    the only columns audit_department_formulas reads."""
    wb = Workbook()
    ws = wb.active
    ws.title = "General Report"
    for item in rows:
        r = item["row"]
        for col, key in ((1, "A"), (13, "M"), (14, "N"), (20, "T")):
            if key in item:
                ws.cell(row=r, column=col, value=item[key])
    path = tmp_path / "mock.xlsx"
    wb.save(path)
    return path


def test_audit_flags_a_sum_range_shorter_than_the_members_present(tmp_path):
    """Defect 3: the sheet has 3 member rows in the block but M only sums 2.
    T's range matches M's (4:5) so only this defect fires, isolated from the
    M-vs-T disagreement check."""
    path = _mock_general_report(tmp_path, [
        {"row": 3, "A": "Development", "M": "=SUM(M4:M5)", "N": "=M3/T3", "T": "=COUNT(M4:M5)"},
        {"row": 4, "A": "a", "M": 7.0},
        {"row": 5, "A": "b", "M": 7.0},
        {"row": 6, "A": "c", "M": 7.0},
    ])
    findings = audit_department_formulas(path, "General Report")
    assert len(findings) == 1
    assert "sums 2 row(s)" in findings[0] and "3 member row(s)" in findings[0]


def test_audit_flags_a_literal_divisor_with_the_numeric_m_member_count(tmp_path):
    """Defect 2: N divides by a literal instead of T, reported with how many
    of the block's members actually have a numeric M (N/A members excluded)."""
    path = _mock_general_report(tmp_path, [
        {"row": 3, "A": "CSQA", "M": "=SUM(M4:M6)", "N": "=M3/5"},
        {"row": 4, "A": "a", "M": 7.0},
        {"row": 5, "A": "b", "M": 7.0},
        {"row": 6, "A": "c", "M": "N/A"},
    ])
    findings = audit_department_formulas(path, "General Report")
    assert len(findings) == 1
    assert "literal 5" in findings[0] and "2 of 3 member row(s)" in findings[0]


def test_audit_does_not_flag_a_team_count_reference_or_a_matching_sum_range(tmp_path):
    """A clean, engine-style department row (SUM range matches the member
    count, N divides by a T reference) must produce no findings at all."""
    path = _mock_general_report(tmp_path, [
        {"row": 3, "A": "Deployment", "M": "=SUM(M4:M5)", "N": "=M3/T3", "T": "=COUNT(M4:M5)"},
        {"row": 4, "A": "a", "M": 7.0},
        {"row": 5, "A": "b", "M": 7.0},
    ])
    assert audit_department_formulas(path, "General Report") == []


def test_audit_flags_m_and_t_disagreeing_about_the_same_block(tmp_path):
    """The most damning single line: M and T are two formulas on the SAME row,
    both naming a M<a>:M<b> range for "this department's members", and they
    disagree — provable from the row's own formula text alone, no member
    count needed. Reproduces the real Jan 25-31 Development row exactly:
    M sums M25:M40 while T counts M25:M41."""
    path = _mock_general_report(tmp_path, [
        {"row": 24, "A": "Development", "M": "=SUM(M25:M40)",
         "N": "=M24/17", "T": '=COUNTIF(M25:M41,">1")'},
        *[{"row": r, "A": f"m{r}", "M": 7.0} for r in range(25, 42)],   # 17 members
    ])
    findings = audit_department_formulas(path, "General Report")
    disagreement = [f for f in findings if "disagree" in f]
    assert len(disagreement) == 1
    assert "M25:M40" in disagreement[0] and "M25:M41" in disagreement[0]


def test_audit_does_not_flag_agreeing_m_and_t_ranges(tmp_path):
    path = _mock_general_report(tmp_path, [
        {"row": 3, "A": "Deployment", "M": "=SUM(M4:M5)", "N": "=M3/T3",
         "T": '=COUNTIF(M4:M5,">1")'},
        {"row": 4, "A": "a", "M": 7.0},
        {"row": 5, "A": "b", "M": 7.0},
    ])
    findings = audit_department_formulas(path, "General Report")
    assert not [f for f in findings if "disagree" in f]


def test_audit_does_not_mistake_a_grand_total_row_for_a_department_member(tmp_path):
    """Regression: three of the five sample sheets predate the Team Count
    column, so their Grand Total row has no N or T formula at all — only
    M='=AVERAGE(...)'. Without recognising that shape, the last department's
    block swallows the Grand Total row as if it were one more member."""
    path = _mock_general_report(tmp_path, [
        {"row": 3, "A": "SQA", "M": "=SUM(M4:M5)", "N": "=M3/2"},
        {"row": 4, "A": "a", "M": 7.0},
        {"row": 5, "A": "b", "M": 7.0},
        {"row": 6, "A": "Grand Total", "M": "=AVERAGE(M4:M5)"},   # no N, no T
    ])
    findings = audit_department_formulas(path, "General Report")
    assert len(findings) == 1
    assert "literal 2" in findings[0] and "2 of 2 member row(s)" in findings[0]


# ------------------------------------------------------- audit_department_rollup

def test_rollup_flags_a_per_head_average_that_disagrees_with_the_sheets_own_n(tmp_path):
    """Rebuilds DeptRow/MemberRow from the sheet's own M values (7.0 and 9.0,
    average 8.0) and compares against a cached N of 7.5 — a stale literal
    divisor, exercising the real per_head_average property against sheet data.
    N is written as a plain number: audit_department_rollup only ever reads N
    through the data_only workbook, exactly how a real cached formula result
    reads back — it does not need N's formula text at all. T carries a
    formula (needed only so _formula_rows recognises row 3 as a department
    row at all — real sample sheets with a Team Count column have both)."""
    path = _mock_general_report(tmp_path, [
        {"row": 3, "A": "CSQA", "M": "=SUM(M4:M5)", "N": 7.5, "T": "=COUNT(M4:M5)"},
        {"row": 4, "A": "a", "M": 7.0},
        {"row": 5, "A": "b", "M": 9.0},
    ])
    findings = audit_department_rollup(path, "General Report")
    assert len(findings) == 1
    assert "8.0000" in findings[0] and "7.5000" in findings[0]


def test_rollup_produces_no_finding_when_n_matches_the_sheets_own_members(tmp_path):
    path = _mock_general_report(tmp_path, [
        {"row": 3, "A": "CSQA", "M": "=SUM(M4:M5)", "N": 8.0, "T": "=COUNT(M4:M5)"},
        {"row": 4, "A": "a", "M": 7.0},
        {"row": 5, "A": "b", "M": 9.0},
    ])
    assert audit_department_rollup(path, "General Report") == []


def test_rollup_skips_the_grand_total_row(tmp_path):
    """The Grand Total row's M is =AVERAGE(...), not =SUM(M<a>:M<b>), so it
    must not be mistaken for a department row with its own N to check."""
    path = _mock_general_report(tmp_path, [
        {"row": 3, "A": "CSQA", "M": "=SUM(M4:M5)", "N": 8.0, "T": "=COUNT(M4:M5)"},
        {"row": 4, "A": "a", "M": 7.0},
        {"row": 5, "A": "b", "M": 9.0},
        {"row": 6, "A": "Grand Total", "M": "=AVERAGE(M4:M5)"},
    ])
    assert audit_department_rollup(path, "General Report") == []


# ------------------------------------------------------- rendered_member_values

def test_rendered_values_come_from_the_workbook_not_the_model(tmp_path):
    """The comparison must read emitted cells, so a renderer defect is visible.

    A fully-absent member has days_reported floored to 0.0 in the model. The
    sheet writes K as a formula, so this asserts against the formula's own
    arithmetic rather than the model's field — which is the gap that let the
    unfloored =I-J defect ship.
    """
    from datetime import date, timedelta
    from wtr.core.assemble import build_report
    from wtr.core.model import LeaveRecord, LedgerRow, RosterEntry, Settings
    from wtr.report.excel_writer import NA, write_workbook
    from scripts.replay_samples import rendered_member_values

    monday = date(2026, 1, 26)
    roster = [RosterEntry("slena", "Tessa Lena", "SQA"),
              RosterEntry("tremont", "Tremont Eastwood", "SQA")]
    leaves = [LeaveRecord("slena", "Leave", monday, monday + timedelta(days=4))]
    report = build_report(
        ledger_rows=[LedgerRow("tremont", monday, 7.0)], leaves=leaves,
        calendar_entries=[], roster=roster, monday=monday, settings=Settings())
    out = write_workbook(report, tmp_path / "rendered.xlsx")

    values = rendered_member_values(out)
    assert "slena" in values
    # K is emitted as =MAX(I-J,0); evaluate it from the sheet's own I and J.
    assert values["slena"]["K"] >= 0.0
    assert values["slena"]["Average"] == NA


def test_m_is_evaluated_so_a_wrong_cell_reference_is_caught():
    """M is H/K. The number is near-redundant with H and K, which are compared
    directly — the point is that a writer emitting =H29/I29 instead of =H29/K29
    diverges here. An unevaluated formula string catches neither."""
    from scripts.replay_samples import _eval_simple_formula
    row = {"H": 35.0, "I": 4.86, "J": 0.0, "K": 5.0}
    assert _eval_simple_formula("=H4/K4", row) == pytest.approx(7.0)
    # The wrong reference evaluates to something else, so the diff surfaces it.
    assert _eval_simple_formula("=H4/I4", row) is None


def test_an_unrecognised_formula_returns_none_rather_than_a_wrong_number():
    """Silent mis-evaluation is worse than a visible gap."""
    from scripts.replay_samples import _eval_simple_formula
    row = {"H": 35.0, "I": 4.86, "J": 0.0, "K": 5.0}
    assert _eval_simple_formula("=SUM(M4:M9)", row) is None
    assert _eval_simple_formula("", row) is None


def test_m_evaluation_does_not_divide_by_zero_when_k_is_zero():
    from scripts.replay_samples import _eval_simple_formula
    assert _eval_simple_formula("=H4/K4", {"H": 0.0, "I": 0.0, "J": 4.86, "K": 0.0}) is None
