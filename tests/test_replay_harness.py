from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

from openpyxl import Workbook, load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.replay_samples import SAMPLE_ROOT, SAMPLES, audit_department_formulas, compare


def test_samples_cover_the_weeks_we_have_workbooks_for():
    """Every workbook under Sample Output with its own General-Report-style
    sheet should have a SampleWeek — otherwise that evidence just sits unused.
    Structural, not a fixed list of filenames: 'General Report-style' means a
    sheet name SAMPLES itself already relies on (so this test's bar rises
    automatically if a future SampleWeek introduces a new sheet-name style).
    """
    known_sheet_names = {s.sheet for s in SAMPLES}
    registered = {s.workbook.resolve() for s in SAMPLES}

    candidates: set[Path] = set()
    for path in SAMPLE_ROOT.rglob("*.xlsx"):
        try:
            wb = load_workbook(path, read_only=True)
        except PermissionError:
            continue        # locked by Excel/OneDrive — can't inspect, can't require either
        if set(wb.sheetnames) & known_sheet_names:
            candidates.add(path.resolve())
        wb.close()

    missing = candidates - registered
    assert not missing, \
        f"workbook(s) with a General-Report-style sheet but no SampleWeek: {missing}"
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
    """Defect 3: the sheet has 3 member rows in the block but M only sums 2."""
    path = _mock_general_report(tmp_path, [
        {"row": 3, "A": "Development", "M": "=SUM(M4:M5)", "N": "=M3/T3", "T": "=COUNT(M4:M6)"},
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
