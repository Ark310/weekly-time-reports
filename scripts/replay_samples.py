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

import sys
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wtr.core.metrics import build_report                      # noqa: E402
from wtr.core.model import RosterEntry, Settings               # noqa: E402
from wtr.core.normalize import rows_from_dicts                 # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_ROOT = ROOT / "Sample Output"
TOLERANCE = 0.01
DEPT_LABELS = {"Business Services", "CSQA", "Deployment", "Development", "SQA",
               "Management", "Grand Total"}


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


def read_general_report(path: Path, sheet: str) -> dict[str, dict[str, float | str | None]]:
    """Read the hand-built result: per-username H, I, J, K and M."""
    wb = load_workbook(path, data_only=True)
    ws = wb[sheet]
    header_row = next(
        r[0].row for r in ws.iter_rows(min_row=1, max_row=6)
        if any(isinstance(c.value, str) and c.value.strip() == "Regular Days" for c in r)
    )
    out: dict[str, dict[str, float | str | None]] = {}
    for row in ws.iter_rows(min_row=header_row + 1, max_row=ws.max_row):
        label = row[0].value
        if not isinstance(label, str) or not label.strip():
            continue
        name = label.strip()
        if name in DEPT_LABELS:
            continue
        r = row[0].row
        out[name] = {
            "H": ws.cell(row=r, column=8).value,
            "I": ws.cell(row=r, column=9).value,
            "J": ws.cell(row=r, column=10).value,
            "K": ws.cell(row=r, column=11).value,
            "M": ws.cell(row=r, column=13).value,
        }
    wb.close()
    return out


def compare(
    expected: dict[str, dict[str, float | str | None]],
    actual: dict[str, dict[str, float | str | None]],
) -> list[str]:
    """Return one human-readable line per difference."""
    diffs: list[str] = []
    for name in sorted(set(expected) - set(actual), key=str.lower):
        diffs.append(f"{name}: on the sample sheet but not produced by the engine")
    for name in sorted(set(actual) - set(expected), key=str.lower):
        diffs.append(f"{name}: produced by the engine but not on the sample sheet")

    for name in sorted(set(expected) & set(actual), key=str.lower):
        for key in sorted(expected[name]):
            want, got = expected[name][key], actual[name].get(key)
            if isinstance(want, (int, float)) and isinstance(got, (int, float)):
                if abs(float(want) - float(got)) > TOLERANCE:
                    diffs.append(f"{name} {key}: sheet={want!r} engine={got!r}")
            elif want != got:
                diffs.append(f"{name} {key}: sheet={want!r} engine={got!r}")
    return diffs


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
            "M": "N/A" if m.average is None else round(m.average, 4),
        }
        for m in report.members
    }
    expected = read_general_report(sample.workbook, sample.sheet)
    lines = compare(expected, produced)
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
        except Exception as exc:                     # noqa: BLE001 - report, don't crash
            print(f"  ERROR {type(exc).__name__}: {exc}")
            total += 1
            continue
        if not diffs:
            print("  exact match")
        for line in diffs:
            print(f"  {line}")
        total += sum(1 for d in diffs if not d.startswith("note:"))
    print(f"\n{total} difference(s) to explain.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
