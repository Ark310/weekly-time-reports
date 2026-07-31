# Weekly Time Ledger Report v0.0.1 — Phase 1: Calculation Engine

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a pure-Python engine that turns a time-ledger CSV, leave records, a holiday calendar and a roster into the finished `General Report` workbook — provably reproducing the historical sample weeks.

**Architecture:** A `wtr/core/` package with no I/O, no Playwright and no PySide6 — plain dataclasses in, a `WeeklyReport` model out. A `wtr/report/` package renders that model to xlsx via openpyxl. Because the core is pure, every calculation rule is unit-testable and the sample-week replay runs offline. Phase 2 (portal extraction) and Phase 3 (GUI + packaging) plug into this engine without changing it.

**Tech Stack:** Python 3.12, openpyxl, pytest. No network, no GUI in this phase.

**Spec:** `docs/superpowers/specs/2026-07-29-weekly-time-ledger-design.md`
**Recon evidence:** `docs/recon/2026-07-29-portal-recon.md`

## Global Constraints

- Python **3.12**. Type hints on all public functions; `from __future__ import annotations` at the top of every module.
- `wtr/core/**` must import **only** the standard library. No openpyxl, no Playwright, no PySide6, no I/O. This is enforced by a test.
- The report week is **Monday to Saturday, six columns, always**. Sunday is never a column.
- Default settings, exact values: `regular_days_baseline = 4.86`, `standard_hours = 7.0`, `half_day_weight = 0.5`, `red_threshold = 7.0`, `holiday_locations = {"Offshore", "Karachi"}`.
- Leave types, exactly three: `Leave`, `Half Day`, `Sick`. `Leave` and `Sick` weigh `1.0`; `Half Day` weighs `half_day_weight`.
- Calendar entry types, exactly two: `Holiday`, `Working Day`.
- Marker text written into cells: `ON LEAVE`, `HALF DAY`, `SICK`.
- Leave-cell styling: fill `FFFFEB9C`, font colour `FF9C5700`.
- Nothing that affects a number is ever silently dropped — it changes the number **and** appears in the deviation log, or it raises.
- Money/hours comparisons in tests use `pytest.approx` with `abs=0.005`.
- Commit after every task. Conventional-commit prefixes (`feat:`, `test:`, `chore:`).

---

## Execution order

Tasks run **1 → 8, then 10, then 9, then 11**.

Task 9's `excel_writer` imports `write_validation_sheet` from Task 10, so Task 10 must
land first or Task 9's tests cannot even import. Nothing else in the plan is
order-sensitive; the numbering is kept as written so task briefs stay stable.

## File Structure

| File | Responsibility |
|---|---|
| `requirements.txt` | openpyxl, pytest |
| `pytest.ini` | test discovery config |
| `wtr/__init__.py` | version constant |
| `wtr/core/model.py` | every dataclass: inputs, `Settings`, output model, `Deviation` |
| `wtr/core/normalize.py` | CSV parsing by header name, date/duration coercion, alias resolution |
| `wtr/core/calendar.py` | week windows, `Regular Days` from the calendar |
| `wtr/core/absence.py` | leave-record expansion to per-person-per-date weights |
| `wtr/core/metrics.py` | grid, member rows, department rollups, grand total, history |
| `wtr/report/brand.py` | Contoso palette, fills, fonts, number formats |
| `wtr/report/excel_writer.py` | renders `WeeklyReport` → xlsx with live formulas |
| `wtr/report/validation_sheet.py` | settings used, holidays applied, deviations, company-wide figures |
| `scripts/replay_samples.py` | runs sample weeks through the engine, diffs vs their `General Report` |
| `tests/test_*.py` | one test module per core/report module |

---

## Task 1: Scaffold and settings

**Files:**
- Create: `requirements.txt`, `pytest.ini`, `wtr/__init__.py`, `wtr/core/__init__.py`, `wtr/report/__init__.py`
- Create: `wtr/core/model.py`
- Test: `tests/__init__.py`, `tests/test_model.py`, `tests/test_core_purity.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `wtr.core.model.Settings` with fields `regular_days_baseline: float`, `standard_hours: float`, `half_day_weight: float`, `red_threshold: float`, `holiday_locations: frozenset[str]`. Frozen dataclass.

- [ ] **Step 1: Write the failing tests**

`tests/test_model.py`:

```python
from __future__ import annotations

from wtr.core.model import Settings


def test_settings_defaults_match_the_spec():
    s = Settings()
    assert s.regular_days_baseline == 4.86
    assert s.standard_hours == 7.0
    assert s.half_day_weight == 0.5
    assert s.red_threshold == 7.0
    assert s.holiday_locations == frozenset({"Offshore", "Karachi"})


def test_settings_is_frozen():
    import dataclasses
    import pytest

    s = Settings()
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.standard_hours = 8.0  # type: ignore[misc]


def test_settings_overrides_are_honoured():
    s = Settings(regular_days_baseline=5.0, standard_hours=8.0)
    assert s.regular_days_baseline == 5.0
    assert s.standard_hours == 8.0
    assert s.half_day_weight == 0.5
```

`tests/test_core_purity.py` — this is the test that enforces the architecture:

```python
from __future__ import annotations

import ast
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent / "wtr" / "core"
IO_METHODS = {"open", "read_text", "write_text", "read_bytes", "write_bytes",
              "listdir", "stat"}


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def _allowed_roots() -> set[str]:
    """Real stdlib, plus our own package. NOT a blocklist.

    A blocklist of known-bad names would pass silently for anything not on it —
    pydantic, attrs, boto3, subprocess. Ten later tasks trust this gate, so it
    must assert what the architecture actually requires.
    """
    return set(sys.stdlib_module_names) | {"wtr"}


def test_core_imports_only_stdlib_and_itself():
    allowed = _allowed_roots()
    offenders = {}
    for py in CORE.rglob("*.py"):
        bad = _imported_roots(py) - allowed
        if bad:
            offenders[py.name] = sorted(bad)
    assert offenders == {}, \
        f"wtr/core must only import stdlib and wtr, found: {offenders}"


def test_core_purity_guard_catches_forbidden_imports(tmp_path):
    """A guard that can pass vacuously is worse than none. Prove it detects.

    Exercises the real _imported_roots + _allowed_roots path against a file
    written outside wtr/core, so the guard can never silently rot. Both this
    test and the guard above call _allowed_roots(), so loosening the rule in
    one place cannot leave the other passing against a stale copy.
    """
    offender = tmp_path / "forbidden_module.py"
    offender.write_text("import openpyxl\nfrom pydantic import BaseModel\n",
                        encoding="utf-8")
    bad = _imported_roots(offender) - _allowed_roots()
    assert bad == {"openpyxl", "pydantic"}


def _io_calls(path: Path) -> list[str]:
    """Names of filesystem calls in one module, found via AST.

    AST rather than a substring grep: a grep false-positives on a docstring
    that merely mentions open(), and misses os.listdir / Path(...).stat().
    """
    hits: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id == "open":
            hits.append("open()")
        elif isinstance(node.func, ast.Attribute) and node.func.attr in IO_METHODS:
            hits.append(f".{node.func.attr}()")
    return hits


def test_core_does_no_file_io():
    offenders = {py.name: calls for py in CORE.rglob("*.py")
                 if (calls := _io_calls(py))}
    assert offenders == {}, f"wtr/core must not touch the filesystem: {offenders}"


def test_io_guard_docstring_no_false_positive(tmp_path):
    """A docstring merely mentioning open() must not trip the guard.

    This is the property the AST walk exists for; the substring grep it
    replaced failed exactly here.
    """
    mentions = tmp_path / "mentions.py"
    mentions.write_text('"""This module never calls open() or read_text."""\n',
                        encoding="utf-8")
    assert _io_calls(mentions) == []


def test_io_guard_detects_listdir_and_stat(tmp_path):
    """The calls the substring grep used to miss entirely."""
    reads = tmp_path / "reads.py"
    reads.write_text("import os\nfrom pathlib import Path\n"
                     "os.listdir('.')\nPath('f.txt').stat()\n", encoding="utf-8")
    calls = _io_calls(reads)
    assert ".listdir()" in calls
    assert ".stat()" in calls
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_model.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr'`

- [ ] **Step 3: Create the scaffold**

`requirements.txt`:

```
openpyxl>=3.1.0
pytest>=7.4.0
```

`pytest.ini`:

```ini
[pytest]
testpaths = tests
python_files = test_*.py
addopts = -q
```

`wtr/__init__.py`:

```python
"""Contoso Weekly Time Ledger Report."""
from __future__ import annotations

__version__ = "0.0.1"
```

`wtr/core/__init__.py`, `wtr/report/__init__.py`, `tests/__init__.py`: empty files.

`wtr/core/model.py`:

```python
"""Every dataclass the engine uses. Pure stdlib — see tests/test_core_purity.py."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Tunable rules. Whatever produced a sheet is stamped into its Validation tab."""

    regular_days_baseline: float = 4.86
    standard_hours: float = 7.0
    half_day_weight: float = 0.5
    red_threshold: float = 7.0
    holiday_locations: frozenset[str] = frozenset({"Offshore", "Karachi"})
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS (4 tests)

- [ ] **Step 5: Commit**

```bash
git add requirements.txt pytest.ini wtr tests
git commit -m "feat: scaffold wtr package with Settings and a core-purity guard"
```

---

## Task 2: Input and output dataclasses

**Files:**
- Modify: `wtr/core/model.py`
- Test: `tests/test_model.py`

**Interfaces:**
- Consumes: `Settings` from Task 1.
- **Extend the import block first.** Task 1 leaves `model.py` importing only
  `dataclass`. This task needs `from dataclasses import dataclass, field` and
  `from datetime import date` — add them, don't assume they're there.
- Produces, all in `wtr.core.model`:
  - `LedgerRow(user: str, day: date, duration: float)`
  - `LeaveRecord(user: str, leave_type: str, from_date: date, to_date: date)`
  - `CalendarEntry(name: str, entry_type: str, day: date, location: str)`
  - `RosterEntry(username: str, display_name: str, department: str, aliases: tuple[str, ...] = (), included: bool = True)`
  - `Absence(weight: float, label: str)`
  - `Deviation(kind: str, subject: str, detail: str)`
  - `MemberRow(...)`, `DeptRow(...)`, `WeeklyReport(...)` — exact fields in Step 3.
  - `MemberRow.is_reporting` → `bool`, True when `average is not None`. This is the "member with a numeric average" predicate that `TeamCount` uses.

- [ ] **Step 1: Write the failing test**

Append to `tests/test_model.py`:

```python
from datetime import date

from wtr.core.model import (
    Absence, CalendarEntry, DeptRow, Deviation, LeaveRecord, LedgerRow,
    MemberRow, RosterEntry, WeeklyReport,
)


def _member(username="x", average=7.5, department="SQA") -> MemberRow:
    return MemberRow(
        username=username, department=department, hours={}, markers={},
        grand_total=0.0, regular_days=4.86, absent_days=0.0,
        days_reported=4.86, average=average,
    )


def test_inputs_construct_with_expected_fields():
    assert LedgerRow(user="moretti", day=date(2026, 1, 26), duration=7.07).duration == 7.07
    assert LeaveRecord("quinlan", "Leave", date(2026, 7, 27), date(2026, 8, 7)).leave_type == "Leave"
    assert CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "Offshore").location == "Offshore"
    r = RosterEntry("A.Patel", "Duarte Patel", "CSQA", aliases=("Duarte.Patel",))
    assert r.included is True and r.aliases == ("Duarte.Patel",)
    assert Absence(0.5, "HALF DAY").weight == 0.5
    assert Deviation("unknown_user", "nolan", "not on roster").kind == "unknown_user"


def test_is_reporting_tracks_a_numeric_average():
    assert _member(average=7.5).is_reporting is True
    assert _member(average=0.0).is_reporting is True     # zero hours is still reporting
    assert _member(average=None).is_reporting is False   # N/A -> excluded from TeamCount


def test_report_model_holds_departments_and_window():
    window = [date(2026, 1, d) for d in range(26, 32)]
    dept = DeptRow(name="SQA", hours={}, grand_total=0.0, members=[_member()])
    rep = WeeklyReport(window=window, departments=[dept], settings_used=None)
    assert len(rep.window) == 6
    assert rep.departments[0].members[0].username == "x"
    assert rep.deviations == []
    assert rep.prior_week_labels == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_model.py -v`
Expected: FAIL — `ImportError: cannot import name 'LedgerRow'`

- [ ] **Step 3: Add the dataclasses**

Append to `wtr/core/model.py`:

```python
# --------------------------------------------------------------------------- inputs

@dataclass(frozen=True)
class LedgerRow:
    """One time entry. `day` is already parsed from the portal's raw ISO string."""

    user: str
    day: date
    duration: float


@dataclass(frozen=True)
class LeaveRecord:
    """A User Holidays row. There is no status field on the portal — every record counts."""

    user: str
    leave_type: str          # "Leave" | "Half Day" | "Sick"
    from_date: date
    to_date: date            # inclusive


@dataclass(frozen=True)
class CalendarEntry:
    """A Holidays & Overtime row."""

    name: str
    entry_type: str          # "Holiday" | "Working Day"
    day: date
    location: str            # "Offshore" | "Onshore" | "Karachi"


@dataclass(frozen=True)
class RosterEntry:
    username: str
    display_name: str
    department: str
    aliases: tuple[str, ...] = ()
    included: bool = True


@dataclass(frozen=True)
class Absence:
    """One resolved absence on one date."""

    weight: float            # 1.0 full day, 0.5 half day
    label: str               # "ON LEAVE" | "HALF DAY" | "SICK"


@dataclass(frozen=True)
class Deviation:
    """Anything the operator must see. Never swallow one of these."""

    kind: str                # e.g. "unknown_user", "bad_duration", "sunday_hours"
    subject: str
    detail: str


# --------------------------------------------------------------------------- output

@dataclass
class MemberRow:
    username: str
    department: str
    hours: dict[date, float]              # only dates with logged hours
    markers: dict[date, str]              # date -> "ON LEAVE" | "HALF DAY" | "SICK"
    grand_total: float                    # column H
    regular_days: float                   # column I
    absent_days: float                    # column J
    days_reported: float                  # column K
    average: float | None                 # column M; None renders as "N/A"
    history: list[float | None] = field(default_factory=list)   # columns O, P, Q
    occurrence: int = 0                                          # column R
    avg_4wk: float | None = None                                 # column S

    @property
    def is_reporting(self) -> bool:
        """True when this member has a numeric average.

        This is exactly the predicate TeamCount uses, and it reproduces the legacy
        divisors: SQA's 14 is 15 members minus slena, whose average is N/A.
        """
        return self.average is not None


@dataclass
class DeptRow:
    name: str
    hours: dict[date, float]
    grand_total: float
    members: list[MemberRow]

    @property
    def team_count(self) -> int:
        return sum(1 for m in self.members if m.is_reporting)

    @property
    def average_sum(self) -> float:
        """Sum of members' numeric averages — a sum of averages, matching legacy."""
        return sum(m.average for m in self.members if m.average is not None)

    @property
    def per_head_average(self) -> float | None:
        return self.average_sum / self.team_count if self.team_count else None


@dataclass
class WeeklyReport:
    window: list[date]                    # six dates, Mon..Sat
    departments: list[DeptRow]
    settings_used: Settings | None
    holidays_applied: list[CalendarEntry] = field(default_factory=list)
    working_days_applied: list[CalendarEntry] = field(default_factory=list)
    deviations: list[Deviation] = field(default_factory=list)
    prior_week_labels: list[str] = field(default_factory=list)
    sunday_hours_excluded: float = 0.0
    company_wide: dict[str, float] = field(default_factory=dict)

    @property
    def members(self) -> list[MemberRow]:
        return [m for d in self.departments for m in d.members]

    @property
    def grand_total(self) -> float:
        return sum(d.grand_total for d in self.departments)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add wtr/core/model.py tests/test_model.py
git commit -m "feat: add engine input and output dataclasses"
```

---

## Task 3: Normalization — dates, durations, CSV, aliases

**Files:**
- Create: `wtr/core/normalize.py`
- Test: `tests/test_normalize.py`

**Interfaces:**
- Consumes: `LedgerRow`, `RosterEntry`, `Deviation` from Task 2.
- Produces, in `wtr.core.normalize`:
  - `parse_task_date(raw: str) -> date`
  - `parse_duration(raw: object) -> float | None` — `None` when unparseable
  - `build_alias_map(roster: Iterable[RosterEntry]) -> dict[str, str]` — lowercased alias/username → canonical username
  - `resolve_user(raw: str, alias_map: dict[str, str]) -> str | None`
  - `rows_from_dicts(records: Iterable[Mapping[str, object]]) -> tuple[list[LedgerRow], list[Deviation]]`

  `rows_from_dicts` takes already-parsed CSV dicts so the core stays I/O-free; Phase 2 hands it `csv.DictReader` output.

- [ ] **Step 1: Write the failing test**

`tests/test_normalize.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_normalize.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.core.normalize'`

- [ ] **Step 3: Write the implementation**

`wtr/core/normalize.py`:

```python
"""Coerce raw portal values into engine types. Pure stdlib."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, datetime

from wtr.core.model import Deviation, LedgerRow, RosterEntry

REQUIRED_COLUMNS = ("UserName", "DURATION", "TASK_DATE")


def parse_task_date(raw: str) -> date:
    """Parse the portal's TASK_DATE, e.g. '2026-01-31T00:00:00'.

    Raises ValueError on anything else — a silently-wrong date would land hours in
    the wrong week, which is worse than failing loudly.
    """
    text = (raw or "").strip()
    if not text:
        raise ValueError("empty TASK_DATE")
    return datetime.fromisoformat(text).date()


def parse_duration(raw: object) -> float | None:
    """Return the duration as a float, or None when it cannot be read."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def build_alias_map(roster: Iterable[RosterEntry]) -> dict[str, str]:
    """Map every known spelling (lowercased) to its canonical username."""
    amap: dict[str, str] = {}
    for entry in roster:
        amap[entry.username.lower()] = entry.username
        for alias in entry.aliases:
            amap[alias.lower()] = entry.username
    return amap


def resolve_user(raw: str, alias_map: Mapping[str, str]) -> str | None:
    return alias_map.get((raw or "").strip().lower())


def rows_from_dicts(
    records: Iterable[Mapping[str, object]],
) -> tuple[list[LedgerRow], list[Deviation]]:
    """Turn CSV dict records into LedgerRows, collecting anything questionable.

    Reads by header NAME, never by position: observed exports have had 14, 16 and 18
    columns with differing extras (Department, Team_Lead, Column1).

    A row with an unreadable DURATION is kept at 0.0 hours and flagged — dropping it
    would quietly shrink someone's total. A row with no user or no date cannot be
    placed at all, so it is flagged and skipped.

    CONTRACT: every record must carry the same keys. Only the first record is checked
    for the required columns, because the intended caller is `csv.DictReader`, which
    derives keys from one header row and so cannot produce a heterogeneous batch. That
    single check catches the real failure — an export that dropped a column entirely —
    with one clear error instead of thousands of per-row deviations. Validating every
    record was considered and rejected: it would let one sparse hand-built dict abort
    an otherwise good 36,000-row run, and a missing key already degrades safely into
    the same visible deviation as a blank value, so no number can be lost either way.
    """
    rows: list[LedgerRow] = []
    deviations: list[Deviation] = []
    checked_columns = False

    for index, record in enumerate(records, start=2):   # start=2: row 1 is the header
        if not checked_columns:
            missing = [c for c in REQUIRED_COLUMNS if c not in record]
            if missing:
                raise KeyError(f"ledger export is missing required column(s): {missing}")
            checked_columns = True

        user = str(record.get("UserName") or "").strip()
        if not user:
            deviations.append(Deviation("missing_user", f"row {index}", "blank UserName; row skipped"))
            continue

        try:
            day = parse_task_date(str(record.get("TASK_DATE") or ""))
        except ValueError as exc:
            deviations.append(
                Deviation("bad_task_date", f"{user} row {index}", f"{exc}; row skipped"))
            continue

        duration = parse_duration(record.get("DURATION"))
        if duration is None:
            deviations.append(Deviation(
                "bad_duration", f"{user} {day.isoformat()}",
                f"unreadable DURATION {record.get('DURATION')!r}; counted as 0.0"))
            duration = 0.0

        rows.append(LedgerRow(user=user, day=day, duration=duration))

    return rows, deviations
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add wtr/core/normalize.py tests/test_normalize.py
git commit -m "feat: normalize portal dates, durations and username aliases"
```

---

## Task 4: Calendar — the week window and Regular Days

**Files:**
- Create: `wtr/core/calendar.py`
- Test: `tests/test_calendar.py`

**Interfaces:**
- Consumes: `CalendarEntry`, `Settings` from Tasks 1–2.
- Produces, in `wtr.core.calendar`:
  - `monday_of(day: date) -> date`
  - `week_window(monday: date) -> list[date]` — six dates Mon..Sat; raises if `monday` isn't a Monday
  - `prior_windows(monday: date, count: int = 3) -> list[list[date]]` — most recent first
  - `week_label(window: Sequence[date]) -> str` — `"01-26 to 01-31"`
  - `RegularDays(value: float, holidays: list[CalendarEntry], working_days: list[CalendarEntry])` — frozen dataclass
  - `regular_days(window, entries, settings) -> RegularDays`
  - `holiday_dates(window, entries, settings) -> set[date]` — used by `absence` to avoid double-subtracting

- [ ] **Step 1: Write the failing test**

`tests/test_calendar.py`:

```python
from __future__ import annotations

from datetime import date

import pytest

from wtr.core.calendar import (
    RegularDays, holiday_dates, monday_of, prior_windows, regular_days,
    week_label, week_window,
)
from wtr.core.model import CalendarEntry, Settings

S = Settings()
JAN26 = date(2026, 1, 26)      # Monday
FEB2 = date(2026, 2, 2)        # Monday


def hol(day: date, location: str = "Offshore", name: str = "H") -> CalendarEntry:
    return CalendarEntry(name, "Holiday", day, location)


def workday(day: date, location: str = "Offshore") -> CalendarEntry:
    return CalendarEntry("Saturday overtime", "Working Day", day, location)


def test_week_window_is_monday_to_saturday():
    w = week_window(JAN26)
    assert len(w) == 6
    assert w[0] == JAN26 and w[-1] == date(2026, 1, 31)
    assert [d.weekday() for d in w] == [0, 1, 2, 3, 4, 5]   # no Sunday


def test_week_window_rejects_a_non_monday():
    with pytest.raises(ValueError, match="Monday"):
        week_window(date(2026, 1, 27))


def test_monday_of_snaps_any_day_back_to_its_monday():
    assert monday_of(date(2026, 1, 31)) == JAN26      # Saturday
    assert monday_of(JAN26) == JAN26                  # already Monday
    assert monday_of(date(2026, 2, 1)) == JAN26       # Sunday belongs to the week before


def test_prior_windows_walks_backwards_most_recent_first():
    got = prior_windows(JAN26, count=3)
    assert [w[0] for w in got] == [date(2026, 1, 19), date(2026, 1, 12), date(2026, 1, 5)]
    assert all(len(w) == 6 for w in got)


def test_week_label_matches_the_historical_header_format():
    assert week_label(week_window(JAN26)) == "01-26 to 01-31"


def test_regular_days_is_the_baseline_when_no_holiday_falls_in_the_week():
    got = regular_days(week_window(JAN26), [hol(FEB2)], S)
    assert got == RegularDays(4.86, [], [])


def test_regular_days_subtracts_a_holiday_inside_the_week():
    """Feb 2-7 2026 contains Kashmir Day on Thursday the 5th, Offshore.
    The published Feb 1-6 sheet shows 3.86 on all 50 rows."""
    entry = hol(date(2026, 2, 5), "Offshore", "Kashmir Day")
    got = regular_days(week_window(FEB2), [entry], S)
    assert got.value == pytest.approx(3.86)
    assert got.holidays == [entry]


def test_regular_days_counts_each_holiday_date_once():
    """Two entries on one date (e.g. an Offshore and a Karachi row) must not
    subtract two days."""
    same_day = [hol(date(2026, 2, 5), "Offshore"), hol(date(2026, 2, 5), "Karachi")]
    assert regular_days(week_window(FEB2), same_day, S).value == pytest.approx(3.86)


def test_regular_days_subtracts_multiple_distinct_holidays():
    entries = [hol(date(2026, 2, 3)), hol(date(2026, 2, 5))]
    assert regular_days(week_window(FEB2), entries, S).value == pytest.approx(2.86)


def test_regular_days_ignores_locations_outside_the_configured_set():
    """Onshore is not ours. This is what protects us from the junk record
    'jhkhjkhjk4' sitting on an Onshore Thursday in December 2025."""
    assert regular_days(week_window(FEB2), [hol(date(2026, 2, 5), "Onshore")], S).value \
        == pytest.approx(4.86)


def test_regular_days_honours_karachi_because_it_is_in_the_default_set():
    assert regular_days(week_window(FEB2), [hol(date(2026, 2, 5), "Karachi")], S).value \
        == pytest.approx(3.86)


def test_working_day_adds_a_day():
    got = regular_days(week_window(JAN26), [workday(date(2026, 1, 31))], S)
    assert got.value == pytest.approx(5.86)
    assert len(got.working_days) == 1


def test_a_working_day_offsets_a_holiday_in_the_same_week():
    entries = [hol(date(2026, 1, 28)), workday(date(2026, 1, 31))]
    assert regular_days(week_window(JAN26), entries, S).value == pytest.approx(4.86)


def test_holiday_dates_returns_only_applicable_in_window_holidays():
    entries = [
        hol(date(2026, 2, 5), "Offshore"),
        hol(date(2026, 2, 5), "Karachi"),        # duplicate date
        hol(date(2026, 2, 4), "Onshore"),        # wrong location
        hol(date(2026, 3, 20), "Offshore"),      # outside the window
        workday(date(2026, 2, 6)),               # not a Holiday
    ]
    assert holiday_dates(week_window(FEB2), entries, S) == {date(2026, 2, 5)}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_calendar.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.core.calendar'`

- [ ] **Step 3: Write the implementation**

`wtr/core/calendar.py`:

```python
"""Week windows and Regular Days. Pure stdlib.

The report week is Monday to Saturday, six columns, always. Sunday is never a column;
`monday_of` therefore treats a Sunday as belonging to the week that just ended.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from wtr.core.model import CalendarEntry, Settings

WEEK_LENGTH = 6              # Mon..Sat
HOLIDAY = "Holiday"
WORKING_DAY = "Working Day"


def monday_of(day: date) -> date:
    """Snap any date back to the Monday of its report week."""
    return day - timedelta(days=day.weekday())


def week_window(monday: date) -> list[date]:
    if monday.weekday() != 0:
        raise ValueError(f"{monday} is not a Monday; use monday_of() first")
    return [monday + timedelta(days=i) for i in range(WEEK_LENGTH)]


def prior_windows(monday: date, count: int = 3) -> list[list[date]]:
    """The `count` windows immediately before `monday`, most recent first."""
    return [week_window(monday - timedelta(weeks=n)) for n in range(1, count + 1)]


def week_label(window: Sequence[date]) -> str:
    """'01-26 to 01-31', matching the historical O/P/Q column headers."""
    return f"{window[0]:%m-%d} to {window[-1]:%m-%d}"


@dataclass(frozen=True)
class RegularDays:
    value: float
    holidays: list[CalendarEntry]
    working_days: list[CalendarEntry]


def _applicable(
    entries: Iterable[CalendarEntry], window: Sequence[date], settings: Settings,
    entry_type: str,
) -> list[CalendarEntry]:
    in_window = set(window)
    return [e for e in entries
            if e.entry_type == entry_type
            and e.day in in_window
            and e.location in settings.holiday_locations]


def regular_days(
    window: Sequence[date], entries: Iterable[CalendarEntry], settings: Settings,
) -> RegularDays:
    """baseline - holidays + working days, counting each DATE once.

    Counting distinct dates matters: a single day can carry both an Offshore and a
    Karachi record, and that is one day off, not two.
    """
    entries = list(entries)
    holidays = _applicable(entries, window, settings, HOLIDAY)
    working = _applicable(entries, window, settings, WORKING_DAY)
    value = (settings.regular_days_baseline
             - len({e.day for e in holidays})
             + len({e.day for e in working}))
    return RegularDays(value=value, holidays=holidays, working_days=working)


def holiday_dates(
    window: Sequence[date], entries: Iterable[CalendarEntry], settings: Settings,
) -> set[date]:
    """Dates already removed from Regular Days by a holiday.

    `absence` skips leave on these dates: the day is gone from Regular Days once
    already, and counting it again would subtract it twice from Days Reported.
    """
    return {e.day for e in _applicable(entries, window, settings, HOLIDAY)}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add wtr/core/calendar.py tests/test_calendar.py
git commit -m "feat: compute week windows and Regular Days from the holiday calendar"
```

---

## Task 5: Absence — expanding leave records

**Files:**
- Create: `wtr/core/absence.py`
- Test: `tests/test_absence.py`

**Interfaces:**
- Consumes: `LeaveRecord`, `Absence`, `Settings` from Tasks 1–2; `holiday_dates` from Task 4.
- Produces, in `wtr.core.absence`:
  - `LEAVE_WEIGHTS: dict[str, str]` mapping lowercased leave type → marker label
  - `absence_by_user(leaves, window, holiday_dates, alias_map, settings) -> tuple[dict[str, dict[date, Absence]], list[Deviation]]`
  - `absent_days(per_date: Mapping[date, Absence]) -> float`

- [ ] **Step 1: Write the failing test**

`tests/test_absence.py`:

```python
from __future__ import annotations

from datetime import date

import pytest

from wtr.core.absence import absence_by_user, absent_days
from wtr.core.calendar import week_window
from wtr.core.model import LeaveRecord, RosterEntry, Settings
from wtr.core.normalize import build_alias_map

S = Settings()
JAN26 = date(2026, 1, 26)
WINDOW = week_window(JAN26)
ROSTER = [
    RosterEntry("A.Patel", "Duarte Patel", "CSQA", aliases=("Duarte.Patel",)),
    RosterEntry("slena", "Tessa Lena", "SQA"),
    RosterEntry("quinlan", "Quinlan Ashby", "CSQA"),
    RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
]
AMAP = build_alias_map(ROSTER)


def run(leaves, holidays=frozenset(), window=WINDOW):
    return absence_by_user(leaves, window, set(holidays), AMAP, S)


def test_leave_and_sick_are_full_days_half_day_is_half():
    got, devs = run([
        LeaveRecord("oakes", "Leave", date(2026, 1, 26), date(2026, 1, 26)),
        LeaveRecord("quinlan", "Sick", date(2026, 1, 27), date(2026, 1, 27)),
        LeaveRecord("slena", "Half Day", date(2026, 1, 28), date(2026, 1, 28)),
    ])
    assert devs == []
    assert got["oakes"][date(2026, 1, 26)].weight == 1.0
    assert got["oakes"][date(2026, 1, 26)].label == "ON LEAVE"
    assert got["quinlan"][date(2026, 1, 27)].label == "SICK"
    assert got["slena"][date(2026, 1, 28)].weight == 0.5
    assert got["slena"][date(2026, 1, 28)].label == "HALF DAY"


def test_leave_type_matching_is_case_insensitive():
    got, devs = run([LeaveRecord("oakes", "half day", date(2026, 1, 26), date(2026, 1, 26))])
    assert devs == []
    assert got["oakes"][date(2026, 1, 26)].weight == 0.5


def test_a_multi_day_range_expands_to_each_date_and_clips_to_the_window():
    """quinlan 7/27 -> 8/7 in the real data; here a range that starts before the window."""
    got, _ = run([LeaveRecord("quinlan", "Leave", date(2026, 1, 22), date(2026, 1, 28))])
    assert sorted(got["quinlan"]) == [JAN26, date(2026, 1, 27), date(2026, 1, 28)]
    assert absent_days(got["quinlan"]) == pytest.approx(3.0)


def test_saturday_counts_and_sunday_never_does():
    """A Mon-Sun range: Saturday the 31st counts, Sunday Feb 1 is outside the window
    anyway, so use a range that straddles the interior Sunday of the prior week."""
    got, _ = run([LeaveRecord("slena", "Leave", JAN26, date(2026, 2, 1))])
    assert date(2026, 1, 31) in got["slena"]          # Saturday counts
    assert date(2026, 2, 1) not in got["slena"]       # Sunday never
    assert absent_days(got["slena"]) == pytest.approx(6.0)


def test_sunday_inside_a_range_is_skipped_not_merely_out_of_window():
    """Window Jan 19-24; the range covers Sunday Jan 25 too. Only Mon-Sat count."""
    window = week_window(date(2026, 1, 19))
    got, _ = absence_by_user(
        [LeaveRecord("quinlan", "Leave", date(2026, 1, 19), date(2026, 1, 25))],
        window, set(), AMAP, S)
    assert len(got["quinlan"]) == 6
    assert all(d.weekday() != 6 for d in got["quinlan"])


def test_leave_landing_on_a_holiday_is_skipped():
    """The holiday already left Regular Days; counting it again would subtract the
    same day from Days Reported twice."""
    got, _ = run(
        [LeaveRecord("oakes", "Leave", date(2026, 1, 27), date(2026, 1, 28))],
        holidays={date(2026, 1, 27)},
    )
    assert sorted(got["oakes"]) == [date(2026, 1, 28)]
    assert absent_days(got["oakes"]) == pytest.approx(1.0)


def test_the_largest_weight_wins_when_records_overlap_on_one_date():
    got, _ = run([
        LeaveRecord("oakes", "Half Day", JAN26, JAN26),
        LeaveRecord("oakes", "Leave", JAN26, JAN26),
    ])
    assert got["oakes"][JAN26].weight == 1.0
    assert got["oakes"][JAN26].label == "ON LEAVE"


def test_three_half_days_sum_to_one_point_five():
    """moretti's hand-typed J=1.5 on the Jan 25-31 sheet was three half days."""
    got, _ = run([
        LeaveRecord("oakes", "Half Day", JAN26, JAN26),
        LeaveRecord("oakes", "Half Day", date(2026, 1, 27), date(2026, 1, 27)),
        LeaveRecord("oakes", "Half Day", date(2026, 1, 28), date(2026, 1, 28)),
    ])
    assert absent_days(got["oakes"]) == pytest.approx(1.5)


def test_records_entirely_outside_the_window_are_ignored():
    got, devs = run([LeaveRecord("oakes", "Leave", date(2026, 3, 2), date(2026, 3, 6))])
    assert got == {} and devs == []


def test_an_alias_resolves_to_the_canonical_username():
    got, devs = run([LeaveRecord("Duarte.Patel", "Leave", JAN26, JAN26)])
    assert devs == []
    assert "A.Patel" in got and "Duarte.Patel" not in got


def test_an_unknown_user_is_flagged_not_dropped_silently():
    got, devs = run([LeaveRecord("nolan", "Leave", JAN26, JAN26)])
    assert got == {}
    assert [d.kind for d in devs] == ["unknown_leave_user"]
    assert "nolan" in devs[0].subject


def test_an_unrecognised_leave_type_counts_as_a_full_day_and_is_flagged():
    got, devs = run([LeaveRecord("oakes", "Bereavement", JAN26, JAN26)])
    assert got["oakes"][JAN26].weight == 1.0
    assert [d.kind for d in devs] == ["unknown_leave_type"]


def test_a_reversed_range_is_flagged_and_skipped():
    got, devs = run([LeaveRecord("oakes", "Leave", date(2026, 1, 28), JAN26)])
    assert got == {}
    assert [d.kind for d in devs] == ["bad_leave_range"]


def test_absent_days_of_nothing_is_zero():
    assert absent_days({}) == 0.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_absence.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.core.absence'`

- [ ] **Step 3: Write the implementation**

`wtr/core/absence.py`:

```python
"""Expand portal leave records into per-person-per-date absence weights.

This module replaces the manual sheet's `COUNTIF(A:G,"half day")`, which never matched
the string "HALF DAYS" and so required eight hand-typed overrides on the Jan 25-31
sheet. Weights come from dated records, so plural spellings and marker placement
stop mattering.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta

from wtr.core.model import Absence, Deviation, LeaveRecord, Settings

SUNDAY = 6

# lowercased portal leave type -> marker written into the cell
LEAVE_LABELS: dict[str, str] = {
    "leave": "ON LEAVE",
    "sick": "SICK",
    "half day": "HALF DAY",
}
HALF_DAY = "half day"


def _dates_in(record: LeaveRecord) -> Iterable[date]:
    day = record.from_date
    while day <= record.to_date:
        yield day
        day += timedelta(days=1)


def _touches_window(record: LeaveRecord, window: Sequence[date]) -> bool:
    """Does this record's span overlap the window at all?

    Every deviation is gated on this, not just the unknown-user one. `build_report`
    calls `absence_by_user` four times per report — the current week plus three
    history windows — with the same full leave list, so an ungated deviation would
    emit four copies per report and keep doing so on every future report.

    Endpoints are normalised with min/max so a reversed range can still be located
    even though it cannot be iterated. O(1), so a far-future `to_date` typo costs
    nothing — iterating to answer this question would walk ~27,000 days.
    """
    start = min(record.from_date, record.to_date)
    end = max(record.from_date, record.to_date)
    return start <= window[-1] and end >= window[0]


def absence_by_user(
    leaves: Iterable[LeaveRecord],
    window: Sequence[date],
    holiday_dates: set[date],
    alias_map: Mapping[str, str],
    settings: Settings,
) -> tuple[dict[str, dict[date, Absence]], list[Deviation]]:
    """Resolve leave records to {canonical username: {date: Absence}}.

    Rules, all observed or agreed:
      * Leave and Sick weigh 1.0; Half Day weighs settings.half_day_weight.
      * Ranges expand per day and are clipped to the Mon-Sat window.
      * Saturday counts. Sunday never counts, even mid-range.
      * A date that is already a holiday is skipped, to avoid double-subtracting.
      * When records overlap on one date, the largest weight wins.
    """
    in_window = set(window)
    result: dict[str, dict[date, Absence]] = {}
    deviations: list[Deviation] = []

    for record in leaves:
        if record.to_date < record.from_date:
            if _touches_window(record, window):
                deviations.append(Deviation(
                    "bad_leave_range", record.user,
                    f"to_date {record.to_date} precedes from_date {record.from_date}; skipped"))
            continue

        user = alias_map.get((record.user or "").strip().lower())
        if user is None:
            if _touches_window(record, window):
                deviations.append(Deviation(
                    "unknown_leave_user", record.user,
                    f"{record.leave_type} {record.from_date}..{record.to_date} "
                    f"is not on the roster; not counted"))
            continue

        key = (record.leave_type or "").strip().lower()
        label = LEAVE_LABELS.get(key)
        if label is None:
            # Only the DEVIATION is conditional. The record is still counted as a
            # full day below — suppressing noise must never suppress a number.
            if _touches_window(record, window):
                deviations.append(Deviation(
                    "unknown_leave_type", f"{user} {record.leave_type!r}",
                    "unrecognised leave type; counted as a full day"))
            label = "ON LEAVE"
        weight = settings.half_day_weight if key == HALF_DAY else 1.0

        for day in _dates_in(record):
            if day not in in_window or day.weekday() == SUNDAY or day in holiday_dates:
                continue
            per_date = result.setdefault(user, {})
            existing = per_date.get(day)
            if existing is None or weight > existing.weight:
                per_date[day] = Absence(weight=weight, label=label)

    return result, deviations


def absent_days(per_date: Mapping[date, Absence]) -> float:
    """Column J for one person."""
    return float(sum(a.weight for a in per_date.values()))
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add wtr/core/absence.py tests/test_absence.py
git commit -m "feat: expand leave records into dated absence weights"
```

---

## Task 6: Metrics — member rows

**Files:**
- Create: `wtr/core/metrics.py`
- Test: `tests/test_metrics_members.py`

**Interfaces:**
- Consumes: everything from Tasks 2–5.
- Produces, in `wtr.core.metrics`:
  - `hours_grid(rows, window, alias_map) -> tuple[dict[str, dict[date, float]], list[Deviation]]`
  - `member_row(username, department, hours, absences, regular, settings) -> MemberRow`
  - `sunday_hours(rows, monday, alias_map) -> float`

- [ ] **Step 1: Write the failing test**

`tests/test_metrics_members.py`:

```python
from __future__ import annotations

from datetime import date

import pytest

from wtr.core.calendar import week_window
from wtr.core.model import Absence, LedgerRow, RosterEntry, Settings
from wtr.core.metrics import hours_grid, member_row, sunday_hours
from wtr.core.normalize import build_alias_map

S = Settings()
JAN26 = date(2026, 1, 26)
WINDOW = week_window(JAN26)
ROSTER = [
    RosterEntry("A.Patel", "Duarte Patel", "CSQA", aliases=("Duarte.Patel",)),
    RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
    RosterEntry("slena", "Tessa Lena", "SQA"),
]
AMAP = build_alias_map(ROSTER)


def test_hours_grid_sums_multiple_entries_per_person_per_day():
    rows = [
        LedgerRow("oakes", JAN26, 4.0),
        LedgerRow("oakes", JAN26, 3.02),
        LedgerRow("oakes", date(2026, 1, 27), 6.58),
    ]
    grid, devs = hours_grid(rows, WINDOW, AMAP)
    assert devs == []
    assert grid["oakes"][JAN26] == pytest.approx(7.02)
    assert grid["oakes"][date(2026, 1, 27)] == pytest.approx(6.58)


def test_hours_grid_drops_rows_outside_the_window_without_complaint():
    rows = [LedgerRow("oakes", date(2026, 1, 20), 8.0), LedgerRow("oakes", JAN26, 7.0)]
    grid, devs = hours_grid(rows, WINDOW, AMAP)
    assert grid["oakes"] == {JAN26: pytest.approx(7.0)}
    assert devs == []


def test_hours_grid_resolves_aliases_and_flags_unknown_users_once():
    rows = [
        LedgerRow("Duarte.Patel", JAN26, 7.0),
        LedgerRow("nolan", JAN26, 3.0),
        LedgerRow("nolan", date(2026, 1, 27), 4.0),
    ]
    grid, devs = hours_grid(rows, WINDOW, AMAP)
    assert grid["A.Patel"][JAN26] == pytest.approx(7.0)
    assert "nolan" not in grid
    assert [d.kind for d in devs] == ["unknown_ledger_user"]
    assert "7.00" in devs[0].detail          # both rows' hours reported together


def test_sunday_hours_reports_what_the_mon_sat_window_excludes():
    rows = [
        LedgerRow("oakes", date(2026, 1, 25), 3.5),    # the Sunday before
        LedgerRow("oakes", JAN26, 7.0),
    ]
    assert sunday_hours(rows, JAN26, AMAP) == pytest.approx(3.5)


def test_member_row_computes_the_full_chain_with_no_absence():
    hours = {JAN26: 7.02, date(2026, 1, 27): 6.58, date(2026, 1, 28): 7.03,
             date(2026, 1, 29): 7.5, date(2026, 1, 30): 7.5}
    m = member_row("oakes", "Business Services", hours, {}, 4.86, S)
    assert m.grand_total == pytest.approx(35.63)
    assert m.regular_days == pytest.approx(4.86)
    assert m.absent_days == pytest.approx(0.0)
    assert m.days_reported == pytest.approx(4.86)
    assert m.average == pytest.approx(35.63 / 4.86)
    assert m.markers == {}
    assert m.is_reporting is True


def test_member_row_with_a_half_day_matches_the_published_sheet():
    """oakes, Jan 25-31: 35.63 hours, one Half Day -> J=0.5, K=4.36."""
    hours = {JAN26: 7.02, date(2026, 1, 27): 6.58, date(2026, 1, 28): 7.03,
             date(2026, 1, 29): 7.5, date(2026, 1, 30): 7.5}
    absences = {date(2026, 1, 31): Absence(0.5, "HALF DAY")}
    m = member_row("oakes", "Business Services", hours, absences, 4.86, S)
    assert m.absent_days == pytest.approx(0.5)
    assert m.days_reported == pytest.approx(4.36)
    assert m.average == pytest.approx(35.63 / 4.36)
    assert m.markers == {date(2026, 1, 31): "HALF DAY"}


def test_member_row_matches_duarte_patel_from_the_published_sheet():
    """7 + 6.75 + 2 + 0.5 = 16.25, one Leave and one Half Day -> J=1.5, K=3.36."""
    hours = {JAN26: 7.0, date(2026, 1, 27): 6.75, date(2026, 1, 28): 2.0,
             date(2026, 1, 30): 0.5}
    absences = {date(2026, 1, 29): Absence(1.0, "ON LEAVE"),
                date(2026, 1, 31): Absence(0.5, "HALF DAY")}
    m = member_row("A.Patel", "CSQA", hours, absences, 4.86, S)
    assert m.grand_total == pytest.approx(16.25)
    assert m.absent_days == pytest.approx(1.5)
    assert m.days_reported == pytest.approx(3.36)
    assert m.average == pytest.approx(16.25 / 3.36)


def test_a_half_day_still_counts_when_hours_were_logged_that_day():
    """The number is kept AND the absence counts — the legacy sheet could only do one."""
    hours = {JAN26: 4.0}
    absences = {JAN26: Absence(0.5, "HALF DAY")}
    m = member_row("oakes", "Business Services", hours, absences, 4.86, S)
    assert m.hours[JAN26] == pytest.approx(4.0)     # not overwritten
    assert m.markers[JAN26] == "HALF DAY"
    assert m.absent_days == pytest.approx(0.5)
    assert m.grand_total == pytest.approx(4.0)


def test_days_reported_is_floored_at_zero_and_average_becomes_none():
    """slena: five full-week Leaves. Legacy left K at -0.14 and typed M as N/A."""
    absences = {d: Absence(1.0, "ON LEAVE") for d in WINDOW[:5]}
    m = member_row("slena", "SQA", {}, absences, 4.86, S)
    assert m.absent_days == pytest.approx(5.0)
    assert m.days_reported == 0.0                  # not -0.14
    assert m.average is None
    assert m.is_reporting is False


def test_expected_hours_is_days_reported_times_standard_hours():
    m = member_row("oakes", "Business Services", {JAN26: 7.0}, {}, 4.86, S)
    assert m.days_reported * S.standard_hours == pytest.approx(34.02)


def test_a_member_with_no_hours_but_days_reported_averages_zero_not_none():
    m = member_row("oakes", "Business Services", {}, {}, 4.86, S)
    assert m.grand_total == 0.0
    assert m.average == pytest.approx(0.0)
    assert m.is_reporting is True
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_metrics_members.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.core.metrics'`

- [ ] **Step 3: Write the implementation**

`wtr/core/metrics.py`:

```python
"""Build the report model: grid, member rows, rollups, history. Pure stdlib."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta

from wtr.core.absence import absent_days
from wtr.core.model import (
    Absence, Deviation, LedgerRow, MemberRow, Settings,
)

SUNDAY = 6


def hours_grid(
    rows: Iterable[LedgerRow],
    window: Sequence[date],
    alias_map: Mapping[str, str],
) -> tuple[dict[str, dict[date, float]], list[Deviation]]:
    """Sum DURATION per canonical user per date, restricted to the window.

    Rows outside the window are simply not this week's business, so they are dropped
    quietly. A row whose user is unknown to the roster IS reported — silently
    discarding logged hours is exactly the failure mode this tool exists to prevent.
    """
    grid: dict[str, dict[date, float]] = {}
    unknown: dict[str, float] = defaultdict(float)
    in_window = set(window)

    for row in rows:
        if row.day not in in_window:
            continue
        user = alias_map.get((row.user or "").strip().lower())
        if user is None:
            unknown[row.user.strip()] += row.duration
            continue
        per_date = grid.setdefault(user, {})
        per_date[row.day] = per_date.get(row.day, 0.0) + row.duration

    deviations = [
        Deviation("unknown_ledger_user", name,
                  f"logged {total:.2f} hours in this window but is not on the roster; "
                  f"not included in any department")
        for name, total in sorted(unknown.items())
    ]
    return grid, deviations


def sunday_hours(
    rows: Iterable[LedgerRow], monday: date, alias_map: Mapping[str, str],
) -> float:
    """Hours logged on the Sunday immediately before the window.

    The report is Mon-Sat by design, but the number is surfaced on the Validation
    sheet so it is never lost without a trace.
    """
    sunday = monday - timedelta(days=1)
    return float(sum(
        r.duration for r in rows
        if r.day == sunday and alias_map.get((r.user or "").strip().lower()) is not None
    ))


def member_row(
    username: str,
    department: str,
    hours: Mapping[date, float],
    absences: Mapping[date, Absence],
    regular: float,
    settings: Settings,
) -> MemberRow:
    """Columns H, I, J, K and M for one person.

    Hours and absences coexist: a half day counts 0.5 even when the person logged
    time that day, and the logged number is preserved rather than overwritten by a
    marker. Days Reported is floored at zero, so a full week of leave yields an
    average of N/A instead of a negative divisor.
    """
    total = float(sum(hours.values()))
    absent = absent_days(absences)
    reported = max(regular - absent, 0.0)
    average = (total / reported) if reported > 0 else None
    return MemberRow(
        username=username,
        department=department,
        hours=dict(hours),
        markers={day: a.label for day, a in absences.items()},
        grand_total=total,
        regular_days=regular,
        absent_days=absent,
        days_reported=reported,
        average=average,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add wtr/core/metrics.py tests/test_metrics_members.py
git commit -m "feat: build the hours grid and per-member metric rows"
```

---

## Task 7: Metrics — rollups, history and the report assembly

**Files:**
- Modify: `wtr/core/metrics.py`
- Test: `tests/test_metrics_report.py`

**Interfaces:**
- Consumes: `hours_grid`, `member_row`, `sunday_hours` from Task 6; calendar and absence helpers.
- Produces, in `wtr.core.metrics`:
  - `occurrence_and_average(current, history, settings) -> tuple[int, float | None]`
  - `build_report(*, ledger_rows, leaves, calendar_entries, roster, monday, settings=Settings(), selected=None, prior_ledger_rows=None) -> WeeklyReport`

  `selected=None` means every included roster member. `prior_ledger_rows` defaults to `ledger_rows` — the same YTD pull normally covers all four weeks; Phase 2 passes a merged list when the window crosses 1 January.

- [ ] **Step 1: Write the failing test**

`tests/test_metrics_report.py`:

```python
from __future__ import annotations

from datetime import date

import pytest

from wtr.core.metrics import build_report, occurrence_and_average
from wtr.core.model import CalendarEntry, LeaveRecord, LedgerRow, RosterEntry, Settings

S = Settings()
JAN26 = date(2026, 1, 26)
ROSTER = [
    RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
    RosterEntry("shaymilan", "Shay Milan", "Business Services"),
    RosterEntry("slena", "Tessa Lena", "SQA"),
    RosterEntry("tremont", "Tremont Eastwood", "SQA"),
    RosterEntry("wynn", "Wynn Riley", "Management", included=False),
]


def hrs(user, day_offset, amount, monday=JAN26):
    return LedgerRow(user, date.fromordinal(monday.toordinal() + day_offset), amount)


# ----------------------------------------------------------------- occurrence / S

def test_occurrence_counts_weeks_below_the_threshold():
    r, s = occurrence_and_average(6.0, [6.5, 8.0, 9.0], S)
    assert r == 2
    assert s == pytest.approx((6.0 + 6.5 + 8.0 + 9.0) / 4)


def test_occurrence_is_zero_and_s_is_none_when_nothing_is_below():
    r, s = occurrence_and_average(7.5, [7.1, 8.0, 9.0], S)
    assert r == 0
    assert s is None          # column S is populated only when R > 0


def test_exactly_seven_is_not_below_seven():
    r, _ = occurrence_and_average(7.0, [7.0, 7.0, 7.0], S)
    assert r == 0


def test_na_entries_are_ignored_by_both_r_and_s():
    """slena: M is N/A, and one prior week is N/A too."""
    r, s = occurrence_and_average(None, [7.6, None, 9.0], S)
    assert r == 0
    assert s is None
    r2, s2 = occurrence_and_average(None, [6.0, None, 9.0], S)
    assert r2 == 1
    assert s2 == pytest.approx((6.0 + 9.0) / 2)


def test_all_four_weeks_below_threshold_gives_four():
    r, _ = occurrence_and_average(6.1, [6.9, 6.9, 2.7], S)
    assert r == 4


# ----------------------------------------------------------------- build_report

def test_build_report_groups_by_department_and_sorts_predictably():
    rows = [hrs("oakes", 0, 7.0), hrs("shaymilan", 0, 7.0), hrs("tremont", 0, 7.0)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    assert [d.name for d in rep.departments] == ["Business Services", "SQA"]
    assert [m.username for m in rep.departments[0].members] == ["oakes", "shaymilan"]
    assert len(rep.window) == 6


def test_excluded_roster_members_never_appear():
    rows = [hrs("oakes", 0, 7.0), hrs("wynn", 0, 8.0)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    assert "Management" not in [d.name for d in rep.departments]
    assert "wynn" not in [m.username for m in rep.members]


def test_a_member_with_no_hours_still_gets_a_row():
    """slena logged nothing all week; only the roster can put him on the sheet."""
    rep = build_report(ledger_rows=[hrs("tremont", 0, 7.0)], leaves=[],
                       calendar_entries=[], roster=ROSTER, monday=JAN26, settings=S)
    sqa = next(d for d in rep.departments if d.name == "SQA")
    assert sorted(m.username for m in sqa.members) == ["slena", "tremont"]


def test_department_and_grand_totals_are_sums_of_their_children():
    rows = [hrs("oakes", 0, 7.02), hrs("oakes", 1, 6.58),
            hrs("shaymilan", 0, 7.32), hrs("tremont", 0, 7.26)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    bs = next(d for d in rep.departments if d.name == "Business Services")
    assert bs.grand_total == pytest.approx(7.02 + 6.58 + 7.32)
    assert bs.hours[JAN26] == pytest.approx(7.02 + 7.32)
    assert rep.grand_total == pytest.approx(7.02 + 6.58 + 7.32 + 7.26)


def test_team_count_excludes_members_whose_average_is_na():
    """SQA's legacy divisor of 14 was 15 members minus slena, whose M is N/A."""
    leaves = [LeaveRecord("slena", "Leave", JAN26, date(2026, 1, 30))]
    rep = build_report(ledger_rows=[hrs("tremont", 0, 7.0)], leaves=leaves,
                       calendar_entries=[], roster=ROSTER, monday=JAN26, settings=S)
    sqa = next(d for d in rep.departments if d.name == "SQA")
    assert sqa.team_count == 1
    assert sqa.per_head_average == pytest.approx(sqa.average_sum / 1)


def test_per_head_average_is_the_sum_of_member_averages_over_team_count():
    rows = [hrs("oakes", 0, 7.0), hrs("shaymilan", 0, 14.0)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    bs = next(d for d in rep.departments if d.name == "Business Services")
    expected_sum = 7.0 / 4.86 + 14.0 / 4.86
    assert bs.average_sum == pytest.approx(expected_sum)
    assert bs.per_head_average == pytest.approx(expected_sum / 2)


def test_a_holiday_reduces_regular_days_for_every_row():
    """Feb 2-7 2026 with Kashmir Day on the 5th -> 3.86 everywhere."""
    feb2 = date(2026, 2, 2)
    entry = CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "Offshore")
    rep = build_report(ledger_rows=[hrs("oakes", 0, 7.0, feb2)], leaves=[],
                       calendar_entries=[entry], roster=ROSTER, monday=feb2, settings=S)
    assert all(m.regular_days == pytest.approx(3.86) for m in rep.members)
    assert rep.holidays_applied == [entry]


def test_prior_week_labels_and_history_are_populated():
    rows = [hrs("oakes", 0, 7.0)]
    prior = [LedgerRow("oakes", date(2026, 1, 19), 20.0),      # week -1
             LedgerRow("oakes", date(2026, 1, 12), 40.0)]      # week -2
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S,
                       prior_ledger_rows=rows + prior)
    assert rep.prior_week_labels == ["01-19 to 01-24", "01-12 to 01-17", "01-05 to 01-10"]
    oakes = next(m for m in rep.members if m.username == "oakes")
    assert oakes.history[0] == pytest.approx(20.0 / 4.86)
    assert oakes.history[1] == pytest.approx(40.0 / 4.86)
    assert oakes.history[2] == pytest.approx(0.0)   # present on roster, no hours


def test_selection_filters_rows_and_recomputes_rollups():
    rows = [hrs("oakes", 0, 7.0), hrs("shaymilan", 0, 21.0), hrs("tremont", 0, 7.0)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S,
                       selected={"oakes", "shaymilan"})
    assert [d.name for d in rep.departments] == ["Business Services"]
    assert rep.grand_total == pytest.approx(28.0)
    # the unfiltered figure is still recorded so the selection can be read in context
    assert rep.company_wide["grand_total"] == pytest.approx(35.0)
    assert rep.company_wide["member_count"] == 4


def test_sunday_hours_are_reported_as_a_deviation():
    rows = [hrs("oakes", 0, 7.0), LedgerRow("oakes", date(2026, 1, 25), 3.5)]
    rep = build_report(ledger_rows=rows, leaves=[], calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    assert rep.sunday_hours_excluded == pytest.approx(3.5)
    assert any(d.kind == "sunday_hours" for d in rep.deviations)


def test_unknown_ledger_and_leave_users_reach_the_deviation_log():
    rows = [hrs("oakes", 0, 7.0), hrs("nolan", 0, 6.0)]
    leaves = [LeaveRecord("fenwick", "Leave", JAN26, JAN26)]
    rep = build_report(ledger_rows=rows, leaves=leaves, calendar_entries=[],
                       roster=ROSTER, monday=JAN26, settings=S)
    kinds = {d.kind for d in rep.deviations}
    assert "unknown_ledger_user" in kinds
    assert "unknown_leave_user" in kinds


def test_settings_used_is_recorded_on_the_report():
    custom = Settings(regular_days_baseline=5.0, standard_hours=8.0)
    rep = build_report(ledger_rows=[hrs("oakes", 0, 8.0)], leaves=[],
                       calendar_entries=[], roster=ROSTER, monday=JAN26, settings=custom)
    assert rep.settings_used is custom
    assert next(m for m in rep.members if m.username == "oakes").regular_days == 5.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_metrics_report.py -v`
Expected: FAIL — `ImportError: cannot import name 'build_report'`

- [ ] **Step 3: Write the implementation**

Append to `wtr/core/metrics.py` (and extend the imports at the top of the file to include `DeptRow`, `WeeklyReport`, `RosterEntry`, `LeaveRecord`, `CalendarEntry`, plus `absence_by_user`, and the calendar helpers):

```python
# --- add to the existing imports at the top of wtr/core/metrics.py ---
# from wtr.core.absence import absence_by_user, absent_days
# from wtr.core.calendar import (
#     holiday_dates, monday_of, prior_windows, regular_days, week_label, week_window,
# )
# from wtr.core.model import (
#     Absence, CalendarEntry, DeptRow, Deviation, LeaveRecord, LedgerRow, MemberRow,
#     RosterEntry, Settings, WeeklyReport,
# )
# from wtr.core.normalize import build_alias_map


def occurrence_and_average(
    current: float | None,
    history: Sequence[float | None],
    settings: Settings,
) -> tuple[int, float | None]:
    """Columns R and S.

    R counts how many of {M, O, P, Q} are numeric and strictly below the threshold.
    N/A weeks are not counted either way. S is the mean of the numeric values, and is
    populated ONLY when R > 0.
    """
    values = [v for v in (current, *history) if v is not None]
    occurrence = sum(1 for v in values if v < settings.red_threshold)
    average = (sum(values) / len(values)) if (occurrence > 0 and values) else None
    return occurrence, average


def _averages_for_window(
    rows: Iterable[LedgerRow],
    leaves: Iterable[LeaveRecord],
    calendar_entries: Iterable[CalendarEntry],
    window: Sequence[date],
    alias_map: Mapping[str, str],
    usernames: Iterable[str],
    settings: Settings,
) -> tuple[dict[str, float | None], list[Deviation]]:
    """Run one window through the same pipeline; return each person's average
    AND that window's deviations.

    Used for the O/P/Q history columns, so a prior week is computed exactly the way
    the current week is — never approximated. Deviations are returned, not discarded:
    an anomaly two weeks back still changes a number printed on THIS report.
    """
    rows = list(rows)
    grid, grid_devs = hours_grid(rows, window, alias_map)
    holidays = holiday_dates(window, calendar_entries, settings)
    absences, leave_devs = absence_by_user(leaves, window, holidays, alias_map, settings)
    regular = regular_days(window, calendar_entries, settings).value

    out: dict[str, float | None] = {}
    for user in usernames:
        user_hours = grid.get(user, {})
        user_absences = absences.get(user, {})
        if not user_hours and not user_absences:
            # No hours AND no leave records: we have no evidence about this person
            # for this week, which is NOT the same as evidence of zero. Returning
            # 0.0 here would make occurrence_and_average count it as a sub-threshold
            # week — measured consequence: a member averaging 7.72 h/day in the
            # current week was flagged R=3, and a new joiner R=4 for weeks before
            # they were employed. The published sheet distinguishes these too:
            # 0.000 for a genuinely idle prior week, N/A for one with no data, and
            # the N/A is excluded from R.
            #
            # Scope: this applies to HISTORY windows only. member_row keeps
            # 0.0-is-a-real-zero for the current week, where we know the pull
            # covered it and the person was expected to be working.
            out[user] = None
            continue
        row = member_row(user, "", user_hours, user_absences, regular, settings)
        out[user] = row.average
    return out, list(grid_devs) + list(leave_devs)


def build_report(
    *,
    ledger_rows: Iterable[LedgerRow],
    leaves: Iterable[LeaveRecord],
    calendar_entries: Iterable[CalendarEntry],
    roster: Iterable[RosterEntry],
    monday: date,
    settings: Settings = Settings(),
    selected: Iterable[str] | None = None,
    prior_ledger_rows: Iterable[LedgerRow] | None = None,
) -> WeeklyReport:
    """Assemble the whole WeeklyReport for one Mon-Sat window.

    `selected` limits which roster members appear; rollups then recompute over the
    selection so the sheet always reconciles with itself, while the unfiltered
    company figures are kept in `company_wide`.
    """
    ledger_rows = list(ledger_rows)
    leaves = list(leaves)
    calendar_entries = list(calendar_entries)
    roster = list(roster)
    history_rows = list(prior_ledger_rows) if prior_ledger_rows is not None else ledger_rows

    monday = monday_of(monday)
    window = week_window(monday)
    alias_map = build_alias_map(roster)

    included = [e for e in roster if e.included]
    all_names = [e.username for e in included]
    chosen = set(selected) if selected is not None else set(all_names)
    active = [e for e in included if e.username in chosen]

    grid, grid_devs = hours_grid(ledger_rows, window, alias_map)
    holidays = holiday_dates(window, calendar_entries, settings)
    absences, leave_devs = absence_by_user(leaves, window, holidays, alias_map, settings)
    reg = regular_days(window, calendar_entries, settings)

    # --- member rows, grouped by department
    by_dept: dict[str, list[MemberRow]] = defaultdict(list)
    for entry in active:
        by_dept[entry.department].append(member_row(
            entry.username, entry.department,
            grid.get(entry.username, {}), absences.get(entry.username, {}),
            reg.value, settings,
        ))

    # --- history: three prior windows through the identical pipeline
    windows_before = prior_windows(monday, count=3)
    labels = [week_label(w) for w in windows_before]
    chosen_names = [e.username for e in active]
    per_window = [
        _averages_for_window(history_rows, leaves, calendar_entries, w,
                             alias_map, chosen_names, settings)
        for w in windows_before
    ]

    departments: list[DeptRow] = []
    for name in sorted(by_dept):
        members = sorted(by_dept[name], key=lambda m: m.username.lower())
        for member in members:
            member.history = [w.get(member.username) for w in per_window]
            member.occurrence, member.avg_4wk = occurrence_and_average(
                member.average, member.history, settings)
        day_hours = {
            day: float(sum(m.hours.get(day, 0.0) for m in members))
            for day in window
            if any(day in m.hours for m in members)
        }
        departments.append(DeptRow(
            name=name, hours=day_hours,
            grand_total=float(sum(m.grand_total for m in members)),
            members=members,
        ))

    # --- deviations
    deviations = list(grid_devs) + list(leave_devs)
    sunday_total = sunday_hours(ledger_rows, monday, alias_map)
    if sunday_total > 0:
        deviations.append(Deviation(
            "sunday_hours", f"{monday - timedelta(days=1)}",
            f"{sunday_total:.2f} hours logged on the Sunday before this Mon-Sat window; "
            f"excluded from the six day columns by design"))

    # --- unfiltered company figures, for context on a filtered run
    company_grid, _ = hours_grid(ledger_rows, window, alias_map)
    company_total = float(sum(
        sum(days.values()) for user, days in company_grid.items()
        if user in set(all_names)
    ))
    company = {"grand_total": company_total, "member_count": float(len(all_names))}

    return WeeklyReport(
        window=window,
        departments=departments,
        settings_used=settings,
        holidays_applied=reg.holidays,
        working_days_applied=reg.working_days,
        deviations=deviations,
        prior_week_labels=labels,
        sunday_hours_excluded=sunday_total,
        company_wide=company,
    )
```

Note for the implementer: `company_wide["member_count"]` is a float because `company_wide` is typed `dict[str, float]`; the test compares it to `4`, which passes since `4.0 == 4`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add wtr/core/metrics.py tests/test_metrics_report.py
git commit -m "feat: assemble departments, rollups and the 4-week history block"
```

---

## Task 8: Brand constants

**Files:**
- Create: `wtr/report/brand.py`
- Test: `tests/test_brand.py`

**Interfaces:**
- Consumes: nothing.
- Produces, in `wtr.report.brand`: `LEAVE_FILL`, `LEAVE_FONT`, `HEADER_FILL`, `HEADER_FONT`, `BOLD`, `DATE_FORMAT`, `HOURS_FORMAT`, `red_rule()`, `amber_rule()`, `strong_red_rule()`.

- [ ] **Step 1: Write the failing test**

`tests/test_brand.py`:

```python
from __future__ import annotations

from wtr.report import brand


def test_leave_styling_matches_the_historical_sheets():
    assert brand.LEAVE_FILL.start_color.rgb == "FFFFEB9C"
    assert brand.LEAVE_FONT.color.rgb == "FF9C5700"


def test_date_and_hours_number_formats():
    assert brand.DATE_FORMAT == "mm-dd-yy"
    assert brand.HOURS_FORMAT == "0.00"


def test_conditional_rules_target_the_expected_comparisons():
    red = brand.red_rule(7.0)
    assert red.operator == "lessThan" and red.formula == ["7"]
    amber = brand.amber_rule(1)
    assert amber.operator == "greaterThan" and amber.formula == ["1"]
    strong = brand.strong_red_rule(2)
    assert strong.operator == "greaterThan" and strong.formula == ["2"]


def test_thresholds_render_without_trailing_noise():
    assert brand.red_rule(7).formula == ["7"]
    assert brand.red_rule(7.5).formula == ["7.5"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_brand.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.report.brand'`

- [ ] **Step 3: Write the implementation**

`wtr/report/brand.py`:

```python
"""Contoso palette and cell styling for the workbook.

Colours are taken from the historical sheets so a generated workbook is visually
indistinguishable from the ones the team already reads.
"""
from __future__ import annotations

from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Font, PatternFill

BRAND = "FF51639E"
BRAND_DEEP = "FF3F4F82"

LEAVE_FILL = PatternFill(start_color="FFFFEB9C", end_color="FFFFEB9C", fill_type="solid")
LEAVE_FONT = Font(color="FF9C5700")

HEADER_FILL = PatternFill(start_color=BRAND, end_color=BRAND, fill_type="solid")
HEADER_FONT = Font(color="FFFFFFFF", bold=True)
BOLD = Font(bold=True)

DATE_FORMAT = "mm-dd-yy"
HOURS_FORMAT = "0.00"

_RED_FILL = PatternFill(start_color="FFFFC7CE", end_color="FFFFC7CE", fill_type="solid")
_RED_FONT = Font(color="FF9C0006")
_AMBER_FILL = PatternFill(start_color="FFFFEB9C", end_color="FFFFEB9C", fill_type="solid")
_AMBER_FONT = Font(color="FF9C5700")
_STRONG_FILL = PatternFill(start_color="FFFF8A8A", end_color="FFFF8A8A", fill_type="solid")
_STRONG_FONT = Font(color="FF7F0000", bold=True)


def _num(value: float) -> str:
    """Render a threshold without a pointless trailing '.0'."""
    return str(int(value)) if float(value).is_integer() else str(value)


def red_rule(threshold: float) -> CellIsRule:
    """Average below the standard working day."""
    return CellIsRule(operator="lessThan", formula=[_num(threshold)],
                      fill=_RED_FILL, font=_RED_FONT)


def amber_rule(band: int) -> CellIsRule:
    """Occurrence above the first band."""
    return CellIsRule(operator="greaterThan", formula=[_num(band)],
                      fill=_AMBER_FILL, font=_AMBER_FONT)


def strong_red_rule(band: int) -> CellIsRule:
    """Occurrence above the second band — the escalation signal."""
    return CellIsRule(operator="greaterThan", formula=[_num(band)],
                      fill=_STRONG_FILL, font=_STRONG_FONT)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add wtr/report/brand.py tests/test_brand.py
git commit -m "feat: add Contoso brand styling for the workbook"
```

---

## Task 9: Excel writer — the General Report sheet

**Files:**
- Create: `wtr/report/excel_writer.py`
- Test: `tests/test_excel_writer.py`

**Interfaces:**
- Consumes: `WeeklyReport` from Task 2, `brand` from Task 8.
- Produces, in `wtr.report.excel_writer`:
  - `HEADERS: tuple[str, ...]` — the I..T header labels
  - `write_general_report(workbook, report) -> Worksheet`
  - `write_workbook(report, path, *, raw_records=None) -> Path`

- [ ] **Step 1: Write the failing test**

`tests/test_excel_writer.py`:

```python
from __future__ import annotations

from datetime import date

import pytest
from openpyxl import Workbook, load_workbook

from wtr.core.metrics import build_report
from wtr.core.model import CalendarEntry, LeaveRecord, LedgerRow, RosterEntry, Settings
from wtr.report.excel_writer import write_general_report, write_workbook

S = Settings()
JAN26 = date(2026, 1, 26)
ROSTER = [
    RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
    RosterEntry("shaymilan", "Shay Milan", "Business Services"),
    RosterEntry("slena", "Tessa Lena", "SQA"),
]


def sample_report(**kw):
    rows = [
        LedgerRow("oakes", JAN26, 7.02),
        LedgerRow("oakes", date(2026, 1, 27), 6.58),
        LedgerRow("shaymilan", JAN26, 7.32),
    ]
    defaults = dict(ledger_rows=rows, leaves=[], calendar_entries=[],
                    roster=ROSTER, monday=JAN26, settings=S)
    defaults.update(kw)
    return build_report(**defaults)


def sheet_for(report):
    wb = Workbook()
    wb.remove(wb.active)
    return write_general_report(wb, report)


def test_banner_and_header_row_match_the_historical_layout():
    ws = sheet_for(sample_report())
    assert ws["I1"].value == "TIME OBSERVATION"
    assert ws["O1"].value == "HOURS IN THE PAST 4 WEEKS"
    assert ws["A2"].value == "Row Labels"
    assert ws["H2"].value == "Grand Total"
    assert ws["I2"].value == "Regular Days"
    assert ws["J2"].value == "Absent days"
    assert ws["K2"].value == "Days Reported"
    assert ws["L2"].value == "Expected Hours"
    assert ws["M2"].value == "Average Daily Rendered Hours"
    assert ws["N2"].value == "Ave Daily Hour per Team"
    assert ws["R2"].value == "Occurrence in the past 4 weeks"
    assert ws["S2"].value == "Ave in the past 4 weeks"
    assert ws["T2"].value == "Team Count"


def test_the_six_date_columns_are_real_dates_mon_to_sat():
    ws = sheet_for(sample_report())
    values = [ws.cell(row=2, column=c).value for c in range(2, 8)]
    assert values[0].date() == JAN26
    assert values[-1].date() == date(2026, 1, 31)
    assert ws["B2"].number_format == "mm-dd-yy"


def test_prior_week_labels_land_in_o_p_q():
    ws = sheet_for(sample_report())
    assert ws["O2"].value == "01-19 to 01-24"
    assert ws["P2"].value == "01-12 to 01-17"
    assert ws["Q2"].value == "01-05 to 01-10"


def test_department_rows_are_bold_and_members_follow():
    ws = sheet_for(sample_report())
    assert ws["A3"].value == "Business Services"
    assert ws["A3"].font.bold is True
    assert ws["A4"].value == "oakes"
    assert ws["A4"].font.bold in (False, None)
    assert ws["A5"].value == "shaymilan"


def test_member_rows_carry_live_formulas_not_values():
    ws = sheet_for(sample_report())
    assert ws["K4"].value == "=I4-J4"
    assert ws["L4"].value == "=K4*7"
    assert ws["M4"].value == "=H4/K4"


def test_absent_days_is_a_computed_value_not_a_countif():
    """Column J is derived from dated leave records. The COUNTIF is the bug we removed."""
    leaves = [LeaveRecord("oakes", "Half Day", date(2026, 1, 31), date(2026, 1, 31))]
    ws = sheet_for(sample_report(leaves=leaves))
    assert ws["J4"].value == pytest.approx(0.5)
    assert not str(ws["J4"].value).startswith("=")


def test_team_count_is_a_count_over_exactly_the_member_rows():
    ws = sheet_for(sample_report())
    assert ws["T3"].value == "=COUNT(M4:M5)"


def test_department_average_divides_by_team_count_not_a_hardcoded_number():
    ws = sheet_for(sample_report())
    assert ws["M3"].value == "=SUM(M4:M5)"
    assert ws["N3"].value == "=M3/T3"


def test_the_sum_range_covers_every_member_row():
    """The legacy sheet's SUM(M25:M40) missed Development's 17th member.

    One department only, so the row numbers are fully determined: header on row 2,
    department on row 3, five members on rows 4-8, Grand Total on row 9.
    """
    roster = [
        RosterEntry("oakes", "Oakes Sandoval", "Business Services"),
        RosterEntry("shaymilan", "Shay Milan", "Business Services"),
    ] + [RosterEntry(f"dev{i}", f"Dev {i}", "Business Services") for i in range(3)]
    ws = sheet_for(sample_report(roster=roster))

    assert ws["A3"].value == "Business Services"
    assert [ws.cell(row=r, column=1).value for r in range(4, 9)] == \
        ["dev0", "dev1", "dev2", "oakes", "shaymilan"]
    assert ws["M3"].value == "=SUM(M4:M8)"
    assert ws["T3"].value == "=COUNT(M4:M8)"
    assert ws["A9"].value == "Grand Total"


def test_a_leave_marker_is_written_when_no_hours_were_logged():
    leaves = [LeaveRecord("oakes", "Leave", date(2026, 1, 29), date(2026, 1, 29))]
    ws = sheet_for(sample_report(leaves=leaves))
    cell = ws["E4"]                      # Thu 29 Jan, oakes
    assert cell.value == "ON LEAVE"
    assert cell.fill.start_color.rgb == "FFFFEB9C"


def test_hours_are_kept_and_the_marker_moves_to_a_note_when_both_exist():
    """This is what makes the day columns reconcile to the Grand Total."""
    rows = [LedgerRow("oakes", JAN26, 4.0), LedgerRow("shaymilan", JAN26, 7.32)]
    leaves = [LeaveRecord("oakes", "Half Day", JAN26, JAN26)]
    ws = sheet_for(sample_report(ledger_rows=rows, leaves=leaves))
    cell = ws["B4"]
    assert cell.value == pytest.approx(4.0)          # number preserved
    assert cell.fill.start_color.rgb == "FFFFEB9C"   # still visibly a half day
    assert cell.comment is not None
    assert "HALF DAY" in cell.comment.text


def test_an_na_average_is_written_as_text_not_a_formula():
    leaves = [LeaveRecord("slena", "Leave", JAN26, date(2026, 1, 31))]
    ws = sheet_for(sample_report(leaves=leaves))
    row = next(r for r in range(3, 12) if ws.cell(row=r, column=1).value == "slena")
    assert ws.cell(row=row, column=13).value == "N/A"


def test_occurrence_is_blank_at_zero_and_s_only_appears_when_r_is_positive():
    ws = sheet_for(sample_report())
    assert ws["R4"].value is None
    assert ws["S4"].value is None


def test_conditional_formatting_is_attached_for_m_oq_and_r():
    ws = sheet_for(sample_report())
    ranges = {str(r.sqref) for r in ws.conditional_formatting}
    assert any("M" in r for r in ranges)
    assert any("O" in r and "Q" in r for r in ranges)
    assert any(r.startswith("R") for r in ranges)


def test_grand_total_row_closes_the_sheet():
    ws = sheet_for(sample_report())
    labels = [ws.cell(row=r, column=1).value for r in range(3, ws.max_row + 1)]
    assert labels[-1] == "Grand Total"
    assert ws.cell(row=ws.max_row, column=1).font.bold is True


def test_write_workbook_produces_the_three_expected_sheets(tmp_path):
    out = write_workbook(sample_report(), tmp_path / "wtr.xlsx",
                         raw_records=[{"UserName": "oakes", "DURATION": "7.02",
                                       "TASK_DATE": "2026-01-26T00:00:00"}])
    assert out.exists()
    wb = load_workbook(out)
    assert wb.sheetnames == ["General Report", "export", "Validation"]
    assert wb["export"]["A1"].value == "UserName"


def test_write_workbook_omits_the_export_sheet_when_no_raw_rows_are_supplied(tmp_path):
    out = write_workbook(sample_report(), tmp_path / "wtr2.xlsx")
    wb = load_workbook(out)
    assert wb.sheetnames == ["General Report", "Validation"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_excel_writer.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.report.excel_writer'`

- [ ] **Step 3: Write the implementation**

`wtr/report/excel_writer.py`:

```python
"""Render a WeeklyReport to xlsx.

Columns K, L, M, N and T are emitted as LIVE Excel formulas so the logic is auditable
inside the workbook. Column J is emitted as a value: it is derived from dated leave
records, which is precisely the fix for the COUNTIF that never matched "HALF DAYS".
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from wtr.core.model import MemberRow, WeeklyReport
from wtr.report import brand
from wtr.report.validation_sheet import write_validation_sheet

SHEET_NAME = "General Report"
NA = "N/A"

HEADERS = (
    "Regular Days", "Absent days", "Days Reported", "Expected Hours",
    "Average Daily Rendered Hours", "Ave Daily Hour per Team",
)
FIRST_DATE_COL = 2      # B
TOTAL_COL = 8           # H
I_COL = 9               # I  Regular Days
J_COL = 10              # J  Absent days
M_COL = 13              # M  Average
N_COL = 14              # N  Ave Daily Hour per Team
O_COL = 15              # O  first history column
R_COL = 18              # R  Occurrence
S_COL = 19              # S  Ave in the past 4 weeks
T_COL = 20              # T  Team Count
HEADER_ROW = 2
COL_WIDTHS = {"A": 18, "H": 11, "I": 12, "J": 11, "K": 13, "L": 14,
              "M": 15, "N": 15, "O": 15, "P": 15, "Q": 15, "R": 16, "S": 15, "T": 11}


def _write_banner_and_headers(ws: Worksheet, report: WeeklyReport) -> None:
    ws.cell(row=1, column=I_COL, value="TIME OBSERVATION").font = brand.BOLD
    ws.cell(row=1, column=O_COL, value="HOURS IN THE PAST 4 WEEKS").font = brand.BOLD

    label = ws.cell(row=HEADER_ROW, column=1, value="Row Labels")
    label.font = brand.HEADER_FONT
    label.fill = brand.HEADER_FILL

    for offset, day in enumerate(report.window):
        cell = ws.cell(row=HEADER_ROW, column=FIRST_DATE_COL + offset,
                       value=datetime(day.year, day.month, day.day))
        cell.number_format = brand.DATE_FORMAT
        cell.font = brand.HEADER_FONT
        cell.fill = brand.HEADER_FILL

    total = ws.cell(row=HEADER_ROW, column=TOTAL_COL, value="Grand Total")
    total.font = brand.HEADER_FONT
    total.fill = brand.HEADER_FILL

    for offset, text in enumerate(HEADERS):
        ws.cell(row=HEADER_ROW, column=I_COL + offset, value=text).font = brand.BOLD

    for offset in range(3):
        text = report.prior_week_labels[offset] if offset < len(report.prior_week_labels) else ""
        ws.cell(row=HEADER_ROW, column=O_COL + offset, value=text).font = brand.BOLD

    ws.cell(row=HEADER_ROW, column=R_COL,
            value="Occurrence in the past 4 weeks").font = brand.BOLD
    ws.cell(row=HEADER_ROW, column=S_COL,
            value="Ave in the past 4 weeks").font = brand.BOLD
    ws.cell(row=HEADER_ROW, column=T_COL, value="Team Count").font = brand.BOLD


def _write_member(ws: Worksheet, row: int, member: MemberRow,
                  window: Sequence, standard_hours: float) -> None:
    ws.cell(row=row, column=1, value=member.username)

    for offset, day in enumerate(window):
        col = FIRST_DATE_COL + offset
        hours = member.hours.get(day)
        marker = member.markers.get(day)
        cell = ws.cell(row=row, column=col)

        if hours is not None:
            cell.value = round(hours, 2)
            cell.number_format = brand.HOURS_FORMAT
            if marker:
                # Keep the number, keep the signal: the day columns must still add
                # up to the Grand Total, which the legacy sheet could not manage.
                cell.fill = brand.LEAVE_FILL
                cell.font = brand.LEAVE_FONT
                cell.comment = Comment(f"{marker} recorded on this date", "WTR")
        elif marker:
            cell.value = marker
            cell.fill = brand.LEAVE_FILL
            cell.font = brand.LEAVE_FONT

    ws.cell(row=row, column=TOTAL_COL, value=round(member.grand_total, 2)) \
        .number_format = brand.HOURS_FORMAT
    ws.cell(row=row, column=I_COL, value=round(member.regular_days, 2))
    ws.cell(row=row, column=J_COL, value=round(member.absent_days, 2))
    ws.cell(row=row, column=11, value=f"=I{row}-J{row}")                    # K
    ws.cell(row=row, column=12, value=f"=K{row}*{_num(standard_hours)}")    # L

    average = ws.cell(row=row, column=M_COL)
    if member.average is None:
        average.value = NA
    else:
        average.value = f"=H{row}/K{row}"
        average.number_format = brand.HOURS_FORMAT

    for offset, value in enumerate(member.history[:3]):
        cell = ws.cell(row=row, column=O_COL + offset)
        cell.value = NA if value is None else round(value, 4)
        if value is not None:
            cell.number_format = brand.HOURS_FORMAT

    if member.occurrence > 0:                       # blank at zero, matching the samples
        ws.cell(row=row, column=R_COL, value=member.occurrence)
    if member.avg_4wk is not None:                  # populated only when R > 0
        ws.cell(row=row, column=S_COL, value=round(member.avg_4wk, 4)) \
            .number_format = brand.HOURS_FORMAT


def _num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def write_general_report(workbook: Workbook, report: WeeklyReport) -> Worksheet:
    ws = workbook.create_sheet(SHEET_NAME)
    _write_banner_and_headers(ws, report)
    settings = report.settings_used
    standard_hours = settings.standard_hours if settings else 7.0
    threshold = settings.red_threshold if settings else 7.0

    row = HEADER_ROW + 1
    member_ranges: list[tuple[int, int]] = []      # (first_member_row, last_member_row)

    for dept in report.departments:
        dept_row = row
        cell = ws.cell(row=dept_row, column=1, value=dept.name)
        cell.font = brand.BOLD
        for offset, day in enumerate(report.window):
            if day in dept.hours:
                c = ws.cell(row=dept_row, column=FIRST_DATE_COL + offset,
                            value=round(dept.hours[day], 2))
                c.font = brand.BOLD
                c.number_format = brand.HOURS_FORMAT
        t = ws.cell(row=dept_row, column=TOTAL_COL, value=round(dept.grand_total, 2))
        t.font = brand.BOLD
        t.number_format = brand.HOURS_FORMAT

        row += 1
        first_member = row
        for member in dept.members:
            _write_member(ws, row, member, report.window, standard_hours)
            row += 1
        last_member = row - 1

        if last_member >= first_member:
            # SUM and COUNT over EXACTLY the member rows — the legacy sheet's
            # SUM(M25:M40) stopped one row short of Development's 17th member.
            span = f"M{first_member}:M{last_member}"
            ws.cell(row=dept_row, column=M_COL, value=f"=SUM({span})").font = brand.BOLD
            ws.cell(row=dept_row, column=N_COL,
                    value=f"=M{dept_row}/T{dept_row}").font = brand.BOLD
            ws.cell(row=dept_row, column=T_COL, value=f"=COUNT({span})")
            member_ranges.append((first_member, last_member))

    # --- Grand Total
    total_row = row
    ws.cell(row=total_row, column=1, value="Grand Total").font = brand.BOLD
    for offset, day in enumerate(report.window):
        value = sum(d.hours.get(day, 0.0) for d in report.departments)
        if value:
            c = ws.cell(row=total_row, column=FIRST_DATE_COL + offset, value=round(value, 2))
            c.font = brand.BOLD
            c.number_format = brand.HOURS_FORMAT
    g = ws.cell(row=total_row, column=TOTAL_COL, value=round(report.grand_total, 2))
    g.font = brand.BOLD
    g.number_format = brand.HOURS_FORMAT
    if member_ranges:
        parts = ",".join(f"K{a}:K{b}" for a, b in member_ranges)
        ws.cell(row=total_row, column=11, value=f"=SUM({parts})").font = brand.BOLD
        parts_l = ",".join(f"L{a}:L{b}" for a, b in member_ranges)
        ws.cell(row=total_row, column=12, value=f"=SUM({parts_l})").font = brand.BOLD
        parts_m = ",".join(f"M{a}:M{b}" for a, b in member_ranges)
        ws.cell(row=total_row, column=M_COL, value=f"=AVERAGE({parts_m})").font = brand.BOLD
        parts_t = ",".join(f"T{a}" for a, _ in member_ranges)
        ws.cell(row=total_row, column=T_COL, value=f"=SUM({_dept_rows(member_ranges)})")

    # --- conditional formatting
    for first, last in member_ranges:
        ws.conditional_formatting.add(f"M{first}:M{last}", brand.red_rule(threshold))
        ws.conditional_formatting.add(
            f"{get_column_letter(O_COL)}{first}:{get_column_letter(O_COL + 2)}{last}",
            brand.red_rule(threshold))
    if member_ranges:
        r_range = f"R{HEADER_ROW + 1}:R{total_row}"
        ws.conditional_formatting.add(r_range, brand.strong_red_rule(2))
        ws.conditional_formatting.add(r_range, brand.amber_rule(1))

    for column, width in COL_WIDTHS.items():
        ws.column_dimensions[column].width = width
    ws.freeze_panes = ws.cell(row=HEADER_ROW + 1, column=2)
    return ws


def _dept_rows(member_ranges: Sequence[tuple[int, int]]) -> str:
    """T cells of each department row: the row immediately above each member block."""
    return ",".join(f"T{first - 1}" for first, _ in member_ranges)


def _write_export_sheet(workbook: Workbook, records: Sequence[Mapping[str, object]]) -> None:
    ws = workbook.create_sheet("export")
    headers = list(records[0].keys())
    ws.append(headers)
    for record in records:
        ws.append([record.get(h) for h in headers])


def write_workbook(
    report: WeeklyReport,
    path: str | Path,
    *,
    raw_records: Iterable[Mapping[str, object]] | None = None,
) -> Path:
    """Write the workbook. Sheet order: General Report, export (if any), Validation."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)

    workbook = Workbook()
    workbook.remove(workbook.active)
    write_general_report(workbook, report)

    records = list(raw_records) if raw_records is not None else []
    if records:
        _write_export_sheet(workbook, records)

    write_validation_sheet(workbook, report)
    workbook.save(target)
    return target
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add wtr/report/excel_writer.py tests/test_excel_writer.py
git commit -m "feat: render the General Report sheet with live auditable formulas"
```

---

## Task 10: Validation sheet

**Files:**
- Create: `wtr/report/validation_sheet.py`
- Test: `tests/test_validation_sheet.py`

**Interfaces:**
- Consumes: `WeeklyReport`, `brand`.
- Produces: `write_validation_sheet(workbook, report) -> Worksheet`.

Note for the implementer: Task 9's `excel_writer` imports this module, so write Task 10 first if executing strictly in order, or create a stub and fill it here. The commit order below assumes Task 9's tests are re-run after this task lands.

- [ ] **Step 1: Write the failing test**

`tests/test_validation_sheet.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_validation_sheet.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.report.validation_sheet'`

- [ ] **Step 3: Write the implementation**

`wtr/report/validation_sheet.py`:

```python
"""The audit trail sheet: what produced this workbook, and what we noticed.

Any sheet can be traced back to the settings, calendar and data that made it. If a
number here is surprising, this tab says why.
"""
from __future__ import annotations

from openpyxl import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from wtr.core.model import WeeklyReport
from wtr.report import brand

SHEET_NAME = "Validation"


def _section(ws: Worksheet, row: int, title: str) -> int:
    cell = ws.cell(row=row, column=1, value=title)
    cell.font = brand.BOLD
    return row + 1


def write_validation_sheet(workbook: Workbook, report: WeeklyReport) -> Worksheet:
    ws = workbook.create_sheet(SHEET_NAME)
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 30
    ws.column_dimensions["C"].width = 70

    row = _section(ws, 1, "Report window")
    ws.cell(row=row, column=1, value="From")
    ws.cell(row=row, column=2, value=report.window[0].isoformat())
    row += 1
    ws.cell(row=row, column=1, value="To")
    ws.cell(row=row, column=2, value=report.window[-1].isoformat())
    row += 1
    ws.cell(row=row, column=1, value="Comparison weeks")
    ws.cell(row=row, column=2, value=", ".join(report.prior_week_labels) or "none")
    row += 2

    settings = report.settings_used
    row = _section(ws, row, "Settings used")
    if settings is not None:
        pairs = [
            ("Regular days baseline", settings.regular_days_baseline),
            ("Standard hours per day", settings.standard_hours),
            ("Half day weight", settings.half_day_weight),
            ("Red threshold", settings.red_threshold),
            ("Holiday locations", ", ".join(sorted(settings.holiday_locations))),
            ("Team Count basis", "members with a numeric average"),
        ]
        for name, value in pairs:
            ws.cell(row=row, column=1, value=name)
            ws.cell(row=row, column=2, value=value)
            row += 1
    row += 1

    row = _section(ws, row, "Calendar applied")
    applied = [(e, "Holiday") for e in report.holidays_applied] + \
              [(e, "Working Day") for e in report.working_days_applied]
    if not applied:
        ws.cell(row=row, column=1, value="none — baseline Regular Days used unchanged")
        row += 1
    else:
        for entry, kind in applied:
            ws.cell(row=row, column=1, value=kind)
            ws.cell(row=row, column=2, value=entry.day.isoformat())
            ws.cell(row=row, column=3, value=f"{entry.name} ({entry.location})")
            row += 1
    row += 1

    row = _section(ws, row, "Company-wide figures (before any selection)")
    ws.cell(row=row, column=1, value="Company-wide grand total")
    ws.cell(row=row, column=2, value=round(report.company_wide.get("grand_total", 0.0), 2))
    row += 1
    ws.cell(row=row, column=1, value="Company-wide member count")
    ws.cell(row=row, column=2, value=report.company_wide.get("member_count", 0.0))
    row += 1
    ws.cell(row=row, column=1, value="Members on this sheet")
    ws.cell(row=row, column=2, value=len(report.members))
    row += 1
    ws.cell(row=row, column=1, value="Sunday hours excluded")
    ws.cell(row=row, column=2, value=round(report.sunday_hours_excluded, 2))
    row += 2

    row = _section(ws, row, "Deviations and notes")
    for header, col in (("Kind", 1), ("Subject", 2), ("Detail", 3)):
        ws.cell(row=row, column=col, value=header).font = brand.BOLD
    row += 1
    if not report.deviations:
        ws.cell(row=row, column=1, value="none")
    else:
        for dev in report.deviations:
            ws.cell(row=row, column=1, value=dev.kind)
            ws.cell(row=row, column=2, value=dev.subject)
            ws.cell(row=row, column=3, value=dev.detail)
            row += 1
    return ws
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/ -v`
Expected: PASS — all modules, including Task 9's writer tests now that the import resolves

- [ ] **Step 5: Commit**

```bash
git add wtr/report/validation_sheet.py tests/test_validation_sheet.py
git commit -m "feat: add the Validation audit sheet"
```

---

## Task 11: Sample-week replay harness

**Files:**
- Create: `scripts/replay_samples.py`
- Test: `tests/test_replay_harness.py`

**Interfaces:**
- Consumes: `rows_from_dicts`, `build_report`, `RosterEntry`.
- Produces, in `scripts.replay_samples`:
  - `SAMPLES: tuple[SampleWeek, ...]` where `SampleWeek(label, workbook, sheet, monday)`
  - `read_export_sheet(path, sheet) -> list[dict[str, object]]`
  - `read_general_report(path, sheet) -> dict[str, dict[str, float | str | None]]`
  - `compare(expected, actual) -> list[str]`
  - `main() -> int`

This is a verification tool, not a CI gate. It reads each sample workbook's own `export`
sheet, runs it through the engine, and diffs against that workbook's `General Report`.
Every non-zero difference is either one of the five known legacy defects or a real bug.

- [ ] **Step 1: Write the failing test**

`tests/test_replay_harness.py`:

```python
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.replay_samples import SAMPLES, compare


def test_samples_cover_the_weeks_we_have_workbooks_for():
    labels = {s.label for s in SAMPLES}
    assert {"Jan 25 - 31", "Feb 1 - 6"} <= labels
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_replay_harness.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'scripts'`

- [ ] **Step 3: Write the implementation**

Create `scripts/__init__.py` (empty) and `scripts/replay_samples.py`:

```python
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
```

- [ ] **Step 4: Run tests, then run the replay and read the output**

Run: `python -m pytest tests/ -v`
Expected: PASS (whole suite)

Run: `python scripts/replay_samples.py`
Expected: differences printed. **Every line must be explainable** as one of the four
documented legacy defects, or as a missing input (leaves and holidays are not in the
sample workbooks, so `J` will read 0 where the analyst hand-typed a marker). Anything
else is an engine bug — stop and fix it before continuing.

Record the explanation for each line in the commit message.

- [ ] **Step 5: Commit**

```bash
git add scripts/__init__.py scripts/replay_samples.py tests/test_replay_harness.py
git commit -m "feat: add the sample-week replay harness for offline verification"
```

---

## Self-Review

**1. Spec coverage**

| Spec section | Covered by |
|---|---|
| §3 Architecture — pure core | Tasks 1–7, enforced by `tests/test_core_purity.py` |
| §5 Normalization, aliases | Task 3 |
| §5 Window Mon–Sat | Task 4 |
| §5 Regular Days, holidays, Working Day, locations | Task 4 |
| §5 Absent days, all rules | Task 5 |
| §5 Days Reported, Expected Hours, Average | Task 6 |
| §5 Department rollups, TeamCount | Tasks 2 (`DeptRow`) + 7 |
| §5 Grand Total | Task 7 + Task 9 |
| §5 History O/P/Q/R/S | Task 7 |
| §5 Filtering + company-wide | Task 7 |
| §6 Workbook, sheets, formulas-vs-values table | Tasks 9–10 |
| §6 Formatting, leave cell with hours + note | Tasks 8–9 |
| §9 Error handling | Tasks 3, 5, 6, 7 (`Deviation` throughout) |
| §10 Testing, replay | Task 11 |

Not in this phase, by design: §4 data acquisition (Phase 2), §7 GUI and §8 seeded roster
(Phase 3). Phase 1 accepts roster and settings as plain inputs, so neither blocks it.

**2. Placeholder scan** — no TBDs, no "add error handling", no "similar to Task N". Every
code step contains runnable code; every test step contains real assertions.

**3. Type consistency** — checked across tasks:

- `MemberRow.is_reporting` defined in Task 2, used by `DeptRow.team_count` (Task 2) and asserted in Tasks 6–7.
- `absence_by_user` returns `tuple[dict[str, dict[date, Absence]], list[Deviation]]` in Task 5; Task 7 unpacks exactly two values.
- `regular_days` returns `RegularDays` in Task 4; Task 7 reads `.value`, `.holidays`, `.working_days`, and Task 10 reads `report.holidays_applied` / `.working_days_applied`, which Task 7 populates from those fields.
- `member_row(username, department, hours, absences, regular, settings)` — same six positional parameters in Tasks 6, 7 and the `_averages_for_window` helper.
- `Settings.standard_hours` used for column L in Task 9 via `report.settings_used`, which Task 7 always sets.
- `write_validation_sheet(workbook, report)` defined in Task 10 and imported by Task 9 — flagged inline in Task 10's preamble, since Task 9's tests only go green once Task 10 lands.
- `week_label` output format `"01-26 to 01-31"` asserted identically in Tasks 4, 7 and 9.

One issue found and fixed inline: Task 9's Grand Total `T` cell originally reused the
member-range string, which would have summed member `T` cells rather than the department
ones. It now uses the `_dept_rows` helper to reference each department row's own `T`.

---

## Execution Handoff

**Plan complete and saved to `docs/superpowers/plans/2026-07-29-wtr-v001-phase1-engine.md`. Two execution options:**

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration

**2. Inline Execution** — Execute tasks in this session using executing-plans, batch execution with checkpoints

**Which approach?**
