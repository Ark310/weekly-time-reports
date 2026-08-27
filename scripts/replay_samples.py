"""Replay the historical sample weeks through the engine and diff the results.

Each sample workbook contains BOTH the raw portal rows (its first sheet) and the
hand-built result (its General Report sheet). That makes it a self-contained fixture:
we can feed the engine the same input the analyst had and compare outputs, with no
portal access.

Expected differences — these are the legacy defects the engine deliberately fixes:
  * Absent days where a "HALF DAYS" cell was hand-overridden.
  * Department averages where the divisor was hardcoded and had gone stale.
  * Development's department average, whose SUM range omitted its 17th member.
  * Days Reported for a fully-absent person (legacy went negative; we floor at zero).

Run:  python scripts/replay_samples.py
"""
from __future__ import annotations

import re
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wtr.core.assemble import build_report                     # noqa: E402
from wtr.core.model import DeptRow, MemberRow, RosterEntry, Settings  # noqa: E402
from wtr.core.normalize import rows_from_dicts                 # noqa: E402
from wtr.report import excel_writer as writer                  # noqa: E402
from wtr.report.excel_writer import NA, write_workbook         # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_ROOT = ROOT / "Sample Output"
TOLERANCE = 0.01

# The legacy sample workbooks and the workbook this engine writes today no longer
# agree on which letter holds what. The samples are files on disk from January
# onwards and will never move; the writer's layout changed when the operator's
# Actual Hours and Difference columns were inserted at M and N, pushing the average
# from M to O, the per-team average from N to P and Team Count from T to V.
#
# So the columns are named for what they MEAN, not for the letter they happen to
# sit under, and each side brings its own numbers. Reusing one set of constants for
# both is how a harness ends up reading Actual Hours and comparing it against an
# average -- both are plausible floats, so nothing would have looked wrong.
LEGACY_AVERAGE_COL = 13         # M on the hand-built sheets
LEGACY_TEAM_AVERAGE_COL = 14    # N
LEGACY_TEAM_COUNT_COL = 20      # T

CURRENT_AVERAGE_COL = writer.O_COL
CURRENT_TEAM_AVERAGE_COL = writer.P_COL
CURRENT_TEAM_COUNT_COL = writer.V_COL

# Defect 3: the legacy SUM range should span exactly the department's own member
# rows. Defect 2: N should divide by a Team Count (T) reference, not a literal.
SUM_RANGE_RE = re.compile(r"^=SUM\(M(\d+):M(\d+)\)$", re.IGNORECASE)
LITERAL_DIVISOR_RE = re.compile(r"^=M\d+/(\d+(?:\.\d+)?)\s*$", re.IGNORECASE)
# Matches both the engine's =COUNT(M25:M41) and the legacy =COUNTIF(M25:M41,">1")
T_RANGE_RE = re.compile(r"^=COUNT(?:IF)?\(M(\d+):M(\d+)", re.IGNORECASE)


@dataclass(frozen=True)
class SampleWeek:
    label: str
    workbook: Path
    sheet: str
    monday: date


SAMPLES: tuple[SampleWeek, ...] = (
    SampleWeek("Jan 4 - 10",
               SAMPLE_ROOT / "January 2026/January 4 - 10/General Time Report.xlsx",
               "Time Ledger Report", date(2026, 1, 5)),
    SampleWeek("Jan 11 - 17",
               SAMPLE_ROOT / "January 2026/January 11  - 17/11 -17 Time Ledger.xlsx",
               "General Report", date(2026, 1, 12)),
    SampleWeek("Jan 18 - 24",
               SAMPLE_ROOT / "January 2026/January 18 - 24/TimeLedger.xlsx",
               "General Report", date(2026, 1, 19)),
    SampleWeek("Jan 25 - 31",
               SAMPLE_ROOT / "January 2026/January 25 - 31/Jan 25 - 31.xlsx",
               "General Report", date(2026, 1, 26)),
    SampleWeek("Feb 1 - 6",
               SAMPLE_ROOT / "February 2026/February 1 - 6/Feb 1 - 7 Time Ledger.xlsx",
               "General Report", date(2026, 2, 2)),
)


def read_export_sheet(path: Path, sheet: str | None = None) -> list[dict[str, object]]:
    """Read the workbook's raw portal rows (its first sheet) as CSV-style dicts."""
    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb[sheet] if sheet else wb[wb.sheetnames[0]]
    rows = ws.iter_rows(values_only=True)
    header = ["" if h is None else str(h).strip() for h in next(rows)]
    records: list[dict[str, object]] = []
    for values in rows:
        record: dict[str, object] = {}
        for name, value in zip(header, values):
            if not name:
                continue
            if isinstance(value, datetime):
                value = value.isoformat()
            record[name] = value
        if record.get("UserName"):
            records.append(record)
    wb.close()
    return records


def _formula_rows(ws, *,
                  average_col: int = LEGACY_AVERAGE_COL,
                  team_average_col: int = LEGACY_TEAM_AVERAGE_COL,
                  team_count_col: int = LEGACY_TEAM_COUNT_COL) -> list[int]:
    """Rows that carry an N and/or T formula, or a Grand-Total-shaped M formula:
    department subtotal rows and the Grand Total row. Structural, so a renamed
    or brand-new department row is still found — unlike a hardcoded label set,
    which would also misread that same row as if it were a member.

    The M-formula check exists because the three earliest sample sheets (Jan
    4-10, Jan 11-17, Jan 18-24) predate the Team Count column: their Grand
    Total row has neither an N nor a T formula, only M="=AVERAGE(...)" pulling
    every department's own M range together — an N/T-only check would miss it
    and let it fall into the last department's member block.

    `ws` must come from a workbook loaded WITHOUT data_only, so cell values are
    formula text ("=M3/6") rather than the last-cached number.

    The column arguments default to the legacy sheets' letters because that is what
    most callers here read. `rendered_member_values` passes the current writer's
    letters instead -- on a sheet this engine wrote today, column 13 is Actual Hours
    and carries no formula on a department row at all, so the legacy defaults would
    find no department rows and silently treat every one of them as a member.
    """
    rows = []
    for r in range(3, ws.max_row + 1):
        n_val = ws.cell(row=r, column=team_average_col).value
        t_val = ws.cell(row=r, column=team_count_col).value
        m_val = ws.cell(row=r, column=average_col).value
        is_n_or_t_formula = (isinstance(n_val, str) and n_val.startswith("=")) or \
            (isinstance(t_val, str) and t_val.startswith("="))
        is_grand_total_m = isinstance(m_val, str) and m_val.upper().startswith("=AVERAGE(")
        if is_n_or_t_formula or is_grand_total_m:
            rows.append(r)
    return rows


def read_general_report(path: Path, sheet: str) -> dict[str, dict[str, float | str | None]]:
    """Read the hand-built result: per-username H, I, J, K and the average.

    Keyed "Average" rather than "M" because the letter is not stable across the two
    layouts this harness reads, and the comparison keys have to mean the same thing
    on both sides of it.

    Department and Grand Total rows are skipped structurally (they carry an N
    and/or T formula), not via a hardcoded label set.
    """
    wb_formulas = load_workbook(path, data_only=False)
    wb = load_workbook(path, data_only=True)
    ws_formulas = wb_formulas[sheet]
    ws = wb[sheet]
    header_row = next(
        r[0].row for r in ws.iter_rows(min_row=1, max_row=6)
        if any(isinstance(c.value, str) and c.value.strip() == "Regular Days" for c in r)
    )
    skip_rows = set(_formula_rows(ws_formulas))
    out: dict[str, dict[str, float | str | None]] = {}
    for row in ws.iter_rows(min_row=header_row + 1, max_row=ws.max_row):
        label = row[0].value
        if not isinstance(label, str) or not label.strip():
            continue
        r = row[0].row
        if r in skip_rows:
            continue
        name = label.strip()
        out[name] = {
            "H": ws.cell(row=r, column=8).value,
            "I": ws.cell(row=r, column=9).value,
            "J": ws.cell(row=r, column=10).value,
            "K": ws.cell(row=r, column=11).value,
            "Average": ws.cell(row=r, column=LEGACY_AVERAGE_COL).value,
        }
    wb_formulas.close()
    wb.close()
    return out


def _eval_simple_formula(text: str, row_values: Mapping[str, float]) -> float | None:
    """Evaluate the three formula shapes this writer emits for K and M.

    openpyxl does not compute formulas, so a workbook we just wrote has formula
    strings where Excel would show numbers. Rather than shell out to Excel, we
    evaluate the exact shapes the writer produces — anything else returns None
    so an unexpected formula is visible rather than silently mis-evaluated.

    Evaluating M matters less for its arithmetic than for its CELL REFERENCES:
    M is H/K and we already compare H and K, so the number is near-redundant,
    but a writer that emitted `=H29/I29` would diverge here and be caught. A
    raw unevaluated formula string catches nothing and, worse, reports a
    mismatch for every member with a numeric average — 115 spurious diffs on
    the Jan 25-31 sample, burying the one signal this function exists for.
    """
    t = (text or "").replace(" ", "")
    if re.fullmatch(r"=MAX\(I(\d+)-J(\d+),0\)", t):
        return max(row_values["I"] - row_values["J"], 0.0)
    if re.fullmatch(r"=I(\d+)-J(\d+)", t):
        return row_values["I"] - row_values["J"]
    if re.fullmatch(r"=H(\d+)/K(\d+)", t):
        k = row_values.get("K", 0.0)
        return row_values["H"] / k if k else None      # K==0 renders as NA, not 0/0
    return None


def rendered_member_values(path: Path) -> dict[str, dict[str, float | str | None]]:
    """Read a workbook THIS ENGINE WROTE: per-member H, I, J, K and the average.

    Deliberately reads emitted cells rather than the WeeklyReport dataclasses,
    so a renderer defect is visible to the replay. Phase 1's Critical — the
    model flooring Days Reported while the sheet emitted an unfloored =I-J —
    was invisible to a model-based comparison.
    """
    wb = load_workbook(path, data_only=False)
    ws = wb["General Report"]
    # Skip department and Grand Total rows STRUCTURALLY, reusing the same helper
    # read_general_report uses on the legacy sheets — they carry an N and/or T
    # formula. Do not introduce a hardcoded department-label set: department names
    # come from the roster and would drift out of sync.
    skip_rows = set(_formula_rows(ws,
                                  average_col=CURRENT_AVERAGE_COL,
                                  team_average_col=CURRENT_TEAM_AVERAGE_COL,
                                  team_count_col=CURRENT_TEAM_COUNT_COL))
    out: dict[str, dict[str, float | str | None]] = {}
    for r in range(3, ws.max_row + 1):
        name = ws.cell(row=r, column=1).value
        if not isinstance(name, str) or not name.strip():
            continue
        if r in skip_rows or ws.cell(row=r, column=9).value is None:
            continue          # department or Grand Total row: no Regular Days cell
        h = ws.cell(row=r, column=8).value
        row_values = {"H": float(h or 0.0),
                      "I": float(ws.cell(row=r, column=9).value or 0.0),
                      "J": float(ws.cell(row=r, column=10).value or 0.0)}
        k_cell = ws.cell(row=r, column=11).value
        k = _eval_simple_formula(str(k_cell), row_values) if isinstance(k_cell, str) \
            else k_cell
        # M's formula references K, so K must be evaluated before M.
        row_values["K"] = float(k) if isinstance(k, (int, float)) else 0.0
        m_cell = ws.cell(row=r, column=CURRENT_AVERAGE_COL).value
        if m_cell == NA:
            average = NA
        elif isinstance(m_cell, str):
            average = _eval_simple_formula(m_cell, row_values)
        else:
            average = m_cell
        out[name.strip()] = {
            "H": h,
            "I": row_values["I"],
            "J": row_values["J"],
            "K": k,
            "Average": average,
        }
    wb.close()
    return out


def audit_department_formulas(path: Path, sheet: str) -> list[str]:
    """Structural audit of a sample's own department subtotal rows — defects 2
    and 3, fully determined by the sheet's own formula text and row layout,
    independent of any roster, leave or holiday data we don't have offline.

    * M vs T range: the department row's own M formula and T formula each
      name a M<a>:M<b> range for "this department's members". When they
      disagree, that is provable from the row's own two formulas alone, with
      no need to count anything else on the sheet — two formulas on the same
      row contradicting each other about where the member block ends.
    * Defect 3 (SUM range vs actual rows): parses each department row's
      M-column SUM(M<a>:M<b>) range and compares it against the sheet's own
      member row count in that block.
    * Defect 2 (literal divisor): flags an N-column divisor that is a literal
      number rather than a Team Count (T) reference, alongside how many of
      that block's members have a numeric M (N/A members excluded).
    """
    wb_formulas = load_workbook(path, data_only=False)
    wb_values = load_workbook(path, data_only=True)
    ws = wb_formulas[sheet]
    wsv = wb_values[sheet]
    findings: list[str] = []

    flagged = _formula_rows(ws)
    for i, row in enumerate(flagged):
        label = str(ws.cell(row=row, column=1).value or "").strip() or f"row {row}"
        block_end = (flagged[i + 1] - 1) if i + 1 < len(flagged) else ws.max_row
        member_rows = [r for r in range(row + 1, block_end + 1)
                       if str(ws.cell(row=r, column=1).value or "").strip()]
        member_count = len(member_rows)

        m_formula = ws.cell(row=row, column=LEGACY_AVERAGE_COL).value
        m_match = SUM_RANGE_RE.match(m_formula) if isinstance(m_formula, str) else None

        t_formula = ws.cell(row=row, column=LEGACY_TEAM_COUNT_COL).value
        t_match = T_RANGE_RE.match(t_formula) if isinstance(t_formula, str) else None
        if m_match and t_match and m_match.groups() != t_match.groups():
            findings.append(
                f"{label} (row {row}): M and T disagree about where this "
                f"department's own member block ends — M sums "
                f"M{m_match.group(1)}:M{m_match.group(2)} via {m_formula!r} but T "
                f"counts M{t_match.group(1)}:M{t_match.group(2)} via {t_formula!r}")

        if m_match:
            first, last = int(m_match.group(1)), int(m_match.group(2))
            span = last - first + 1
            if span != member_count:
                findings.append(
                    f"{label} (row {row}): M sums {span} row(s) via {m_formula!r} "
                    f"but the sheet has {member_count} member row(s) in this "
                    f"block (rows {row + 1}-{block_end})")

        n_formula = ws.cell(row=row, column=LEGACY_TEAM_AVERAGE_COL).value
        div_match = LITERAL_DIVISOR_RE.match(n_formula) if isinstance(n_formula, str) else None
        if div_match:
            numeric_members = sum(
                1 for r in member_rows
                if isinstance(wsv.cell(row=r, column=LEGACY_AVERAGE_COL).value, (int, float)))
            findings.append(
                f"{label} (row {row}): N divides by the literal {div_match.group(1)} "
                f"via {n_formula!r} instead of a Team Count reference; "
                f"{numeric_members} of {member_count} member row(s) in this block "
                f"have a numeric M")

    wb_formulas.close()
    wb_values.close()
    return findings


def audit_department_rollup(path: Path, sheet: str) -> list[str]:
    """Rebuild each department's per_head_average from the sheet's OWN member
    M values and department blocks, using the real DeptRow/MemberRow rollup
    code from wtr.core.model, and compare it against the sheet's own cached N
    value.

    This is independent of both the numeric replay (no roster or leave data
    needed — the averages come directly from the sheet) and the structural
    checks above (it exercises the actual per_head_average implementation
    against real data, rather than re-deriving the same conclusion by parsing
    formula text and counting rows).
    """
    wb_formulas = load_workbook(path, data_only=False)
    wb_values = load_workbook(path, data_only=True)
    ws = wb_formulas[sheet]
    wsv = wb_values[sheet]
    findings: list[str] = []

    flagged = _formula_rows(ws)
    for i, row in enumerate(flagged):
        m_formula = ws.cell(row=row, column=LEGACY_AVERAGE_COL).value
        if not (isinstance(m_formula, str) and SUM_RANGE_RE.match(m_formula)):
            continue        # not a department row (e.g. the Grand Total row)
        label = str(ws.cell(row=row, column=1).value or "").strip() or f"row {row}"
        block_end = (flagged[i + 1] - 1) if i + 1 < len(flagged) else ws.max_row
        member_rows = [r for r in range(row + 1, block_end + 1)
                       if str(ws.cell(row=r, column=1).value or "").strip()]

        members = []
        for r in member_rows:
            value = wsv.cell(row=r, column=LEGACY_AVERAGE_COL).value
            average = value if isinstance(value, (int, float)) else None
            members.append(MemberRow(
                username=str(ws.cell(row=r, column=1).value), department=label,
                hours={}, markers={}, grand_total=0.0, regular_days=0.0,
                absent_days=0.0, days_reported=0.0, average=average))
        dept = DeptRow(name=label, hours={}, grand_total=0.0, members=members)

        n_value = wsv.cell(row=row, column=LEGACY_TEAM_AVERAGE_COL).value
        if dept.team_count and isinstance(n_value, (int, float)):
            computed = dept.per_head_average
            if abs(computed - n_value) > TOLERANCE:
                findings.append(
                    f"{label} (row {row}): per_head_average computed from the "
                    f"sheet's own {dept.team_count} numeric member M value(s) is "
                    f"{computed:.4f}, but the sheet's own cached N is {n_value:.4f}")

    wb_formulas.close()
    wb_values.close()
    return findings


def _diff_entries(
    expected: dict[str, dict[str, float | str | None]],
    actual: dict[str, dict[str, float | str | None]],
) -> list[tuple[str, str | None, str]]:
    """(name, key, line) for every difference; key is None for a member present
    on only one side.

    Factored out of compare() so replay() can tell a GENUINE renderer defect
    apart from a mere formatting difference. produced[...]["Average"] is rounded to 4
    places but rendered_member_values(...) returns the formula's raw float, so
    the same underlying mismatch (both sides disagree with the sheet) renders
    as two different strings — comparing compare()'s line TEXT between the
    model and rendered runs would flag that as a false "renderer-only" diff.
    Comparing (name, key) pairs instead — using this same tolerance rule on
    both sides — cancels that out and leaves only real disagreements.
    """
    entries: list[tuple[str, str | None, str]] = []
    for name in sorted(set(expected) - set(actual), key=str.lower):
        entries.append(
            (name, None, f"{name}: on the sample sheet but not produced by the engine"))
    for name in sorted(set(actual) - set(expected), key=str.lower):
        entries.append(
            (name, None, f"{name}: produced by the engine but not on the sample sheet"))

    for name in sorted(set(expected) & set(actual), key=str.lower):
        for key in sorted(expected[name]):
            want, got = expected[name][key], actual[name].get(key)
            if isinstance(want, (int, float)) and isinstance(got, (int, float)):
                if abs(float(want) - float(got)) > TOLERANCE:
                    entries.append((name, key, f"{name} {key}: sheet={want!r} engine={got!r}"))
            elif want != got:
                entries.append((name, key, f"{name} {key}: sheet={want!r} engine={got!r}"))
    return entries


def compare(
    expected: dict[str, dict[str, float | str | None]],
    actual: dict[str, dict[str, float | str | None]],
) -> list[str]:
    """Return one human-readable line per difference."""
    return [line for _, _, line in _diff_entries(expected, actual)]


def _roster_from_records(records: list[dict[str, object]]) -> list[RosterEntry]:
    """Derive a roster from the sample's own Department column when it has one."""
    seen: dict[str, str] = {}
    for record in records:
        user = str(record.get("UserName") or "").strip()
        dept = str(record.get("Department") or "").strip()
        if user and dept and dept.lower() != "null":
            seen.setdefault(user, dept)
    return [RosterEntry(u, u, d) for u, d in sorted(seen.items(), key=lambda kv: kv[0].lower())]


def replay(sample: SampleWeek) -> list[str]:
    records = read_export_sheet(sample.workbook)
    roster = _roster_from_records(records)
    if not roster:
        return [f"{sample.label}: the export sheet has no Department column; "
                f"supply a roster to replay this week"]

    rows, devs = rows_from_dicts(records)
    report = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                         roster=roster, monday=sample.monday, settings=Settings())

    produced = {
        m.username: {
            "H": round(m.grand_total, 2),
            "I": round(m.regular_days, 2),
            "J": round(m.absent_days, 2),
            "K": round(m.days_reported, 2),
            "Average": "N/A" if m.average is None else round(m.average, 4),
        }
        for m in report.members
    }
    expected = read_general_report(sample.workbook, sample.sheet)
    lines = compare(expected, produced)

    # Also compare what the WORKBOOK ITSELF renders against the model directly:
    # "does the sheet the user opens agree with the model?" A model comparison
    # against the sample sheet alone cannot see a renderer defect — that is
    # exactly how the unfloored =I-J shipped: the model floored Days Reported at
    # zero while Excel recomputed -0.14 from the emitted formula, and nothing was
    # reading the cell. Comparing produced against expected instead of against
    # rendered would also suppress a renderer bug on any (name, key) where the
    # model already disagrees with the legacy sheet — every documented legacy
    # defect (stale divisors, HALF DAYS overrides, the floor itself) — so the
    # two must be compared to each other, not each separately to the sheet.
    with tempfile.TemporaryDirectory() as tmp_dir:
        rendered_path = write_workbook(report, Path(tmp_dir) / "rendered.xlsx")
        rendered = rendered_member_values(rendered_path)
    lines.extend(f"[renderer] {line}"
                 for _, _, line in _diff_entries(produced, rendered))

    if devs:
        lines.extend(f"note: {d.kind} {d.subject} — {d.detail}" for d in devs)
    return lines


def main() -> int:
    total = 0
    for sample in SAMPLES:
        print(f"\n=== {sample.label} ===")
        if not sample.workbook.exists():
            print(f"  SKIP — workbook not found: {sample.workbook}")
            continue
        try:
            diffs = replay(sample)
            audit_lines = audit_department_formulas(sample.workbook, sample.sheet)
            rollup_lines = audit_department_rollup(sample.workbook, sample.sheet)
        except PermissionError as exc:
            # OneDrive/Excel can hold an exclusive lock on a file that's open
            # elsewhere. That is not evidence of a defect in this workbook —
            # skip it rather than counting it as a failure.
            print(f"  SKIP — file is locked (open in Excel/OneDrive?): {exc}")
            continue
        except Exception as exc:                     # noqa: BLE001 - report, don't crash
            print(f"  ERROR {type(exc).__name__}: {exc}")
            total += 1
            continue
        if not diffs:
            print("  exact match")
        for line in diffs:
            print(f"  {line}")
        for line in audit_lines:
            print(f"  [formula audit] {line}")
        for line in rollup_lines:
            print(f"  [rollup check] {line}")
        total += sum(1 for d in diffs if not d.startswith("note:"))
    print(f"\n{total} difference(s) to explain.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
