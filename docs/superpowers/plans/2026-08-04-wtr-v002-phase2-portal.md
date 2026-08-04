# Weekly Time Ledger Report v0.0.2 — Phase 2: Portal Extraction + CLI

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Pull all four datasets off portal.contoso.example with Playwright and feed them to the Phase 1 engine, so one command produces the real weekly workbook.

**Architecture:** A `wtr/portal/` package of **per-page adapters** (the pages genuinely differ — the leaves table pages with `aria-label="Next page"`, the users table with `title="Next"`), each returning the plain dataclasses `wtr/core/` already consumes. A `wtr/store/` package persists the roster and settings as JSON under `~/.contoso/`. A thin `wtr/cli.py` wires login → four pulls → `build_report` → `write_workbook`. The pure core is untouched except for a mechanical split.

**Tech Stack:** Python 3.12, Playwright (sync API, system Chrome), keyring, openpyxl, pytest.

**Spec:** `docs/superpowers/specs/2026-07-29-weekly-time-ledger-design.md` §4
**Recon (every portal fact below is observed, not assumed):** `docs/recon/2026-07-29-portal-recon.md`
**Open items and corrections carried from Phase 1:** `docs/PHASE2-HANDOFF.md`

## Execution Order

**Execute in this order: 1, 2, 3, 4, 7, 6, 8, 9, 5, 10, 11, 12.**

(An earlier version of this line omitted Task 5 entirely — eleven entries for twelve tasks. Task 5 is the ledger adapter, the project's primary data source. It depends only on Task 3's browser and the existing `wtr.core.normalize`, so its position is flexible, but it must not be dropped.)

Task 6 (`leaves.py`) imports `read_all_rows` from `wtr.portal.table`, which Task 7 creates. Task 7 depends on nothing from Task 6, so running 7 first removes the forward reference entirely. Numbering is left as-is so task numbers stay stable in reviews and the ledger.

**Test counts in each task's verification step are indicative, not binding.** The binding requirements are: no existing test is deleted or weakened, and the whole suite is green. If your count differs from the number written, report the actual number — do not adjust a test to reach the printed one.

## Global Constraints

- Python **3.12**. Type hints on all public functions; `from __future__ import annotations` at the top of every module.
- `wtr/core/**` stays pure — stdlib only, no I/O. Enforced by `tests/test_core_purity.py`, which resolves full dotted import paths **including relative ones** and rejects any `wtr.*` outside `wtr.core`. **A `wtr/portal/` import inside `wtr/core/` will fail the suite, correctly.**
- **The portal API cannot be called directly.** Report execution uses an encrypted envelope (`encryptedKey`/`iv`/`encryptedData`/`authTag`/`nonce`/`sessionId`); plain endpoints return 401 for cookie-only requests and the bearer token is not a readable JWT. **Drive the UI and let the app authenticate itself.** Do not attempt to reproduce their crypto.
- **Read-only on the portal, always.** Never click `Edit`, `Delete`, `Add`, `Update User`, or any save control. The only mutating-looking action permitted is `Export CSV`, which only downloads.
- **Contoso org only.** The user list holds 298 people across 30 organisations. Before reading or clicking any row, assert `Organization == "Contoso"`.
- **Never dispatch synthetic DOM events on Angular controls.** Setting `select.value` plus a synthetic `change` made the leaves pager vanish from the DOM entirely. Use Playwright's `select_option`/`click`, which dispatch trusted events.
- **Paginate by waiting for content to change**, not a fixed delay: click Next, then poll until the first row's key differs.
- Retry with backoff on every portal step — `Reports/84/execute` was observed returning `500` then `200`.
- Credentials: Windows keyring service `ContosoKBScraper-TicketPortal`, username from config. **Never log, print, or write a password anywhere.**
- Portal dates render `M/D/YYYY`; `TASK_DATE` in the CSV is ISO `2026-01-31T00:00:00`.
- Leave types are exactly `Leave`, `Half Day`, `Sick`. Calendar entry types exactly `Holiday`, `Working Day`. Holiday locations `Offshore`, `Onshore`, `Karachi`; only `Offshore` and `Karachi` apply.
- Tests compare floats with `pytest.approx`. Conventional-commit prefixes. Suite starts at **144 passing** and must never go below.
- **No test may hit the live portal.** Adapters are tested against saved HTML fixtures. Live checks are separate, opt-in, and marked.

---

## File Structure

| File | Responsibility |
|---|---|
| `wtr/core/metrics.py` | **shrinks** — per-member math only: `hours_grid`, `sunday_hours`, `member_row`, `occurrence_and_average` |
| `wtr/core/assemble.py` | **new** — `build_report`, `_averages_for_window`, calendar-ignored deviations |
| `scripts/replay_samples.py` | **modified** — compares the rendered workbook, not engine dataclasses |
| `wtr/portal/browser.py` | Playwright lifecycle: one browser, one shared context, `new_page()` |
| `wtr/portal/login.py` | authenticate once on the shared context |
| `wtr/portal/paging.py` | shared table helpers: rows-per-page, wait-for-change pagination, header-indexed cell reads |
| `wtr/portal/ledger.py` | run report 84 (and Last Year), capture `Export CSV`, parse to `LedgerRow` |
| `wtr/portal/leaves.py` | page `/timeledger/user-holidays` → `LeaveRecord` |
| `wtr/portal/holidays.py` | read `/timeledger/holidays` → `CalendarEntry` |
| `wtr/portal/roster.py` | page `/admin/users`, Contoso-only → `RosterEntry` |
| `wtr/store/config.py` | non-secret settings JSON at `~/.contoso/wtr_settings.json` |
| `wtr/store/roster.py` | roster JSON: username, display name, department, aliases, included |
| `wtr/store/creds.py` | keyring password lookup — never persists a secret |
| `wtr/cli.py` | `python -m wtr` — argument parsing, orchestration, output path |
| `wtr/__main__.py` | entry point delegating to `cli.main()` |
| `tests/fixtures/portal/*.html` | saved page fixtures, one per adapter |
| `tests/test_portal_*.py` | adapter tests against fixtures |
| `tests/test_store_*.py` | store round-trip tests |
| `tests/test_cli.py` | CLI wiring with a fake portal layer |
| `tests/live/test_portal_live.py` | opt-in live checks, deselected by default |

---

## Task 1: Split `metrics.py` into per-member math and assembly

**Files:**
- Modify: `wtr/core/metrics.py` (310 lines — remove the assembly half)
- Create: `wtr/core/assemble.py`
- Modify: `tests/test_metrics_report.py` (import from the new module)
- Modify: `scripts/replay_samples.py` (import `build_report` from its new home)

**Interfaces:**
- Consumes: everything already in `wtr/core/`.
- Produces: `wtr.core.assemble.build_report(*, ledger_rows, leaves, calendar_entries, roster, monday, settings=Settings(), selected=None, prior_ledger_rows=None) -> WeeklyReport` — **signature unchanged**. `wtr.core.metrics` keeps `hours_grid`, `sunday_hours`, `member_row`, `occurrence_and_average`.

This is a **pure move**. No behaviour changes, no signature changes. The point is that Phase 2 adds pull-coverage dates to the assembly half and Phase 3 adds selection logic; the seam is clean now and will not be once the GUI needs partial recomputes.

- [ ] **Step 1: Confirm the baseline before touching anything**

Run: `python -m pytest tests/`
Expected: `144 passed`. Record the number — it must be identical at the end.

- [ ] **Step 2: Create `wtr/core/assemble.py` by moving the assembly functions**

Move these from `metrics.py`, unchanged: `_calendar_ignored_deviations`, `_averages_for_window`, `build_report`. Also move `_sunday_hours_deviation` **only if** `metrics.py` no longer references it after the move — check, don't assume.

Header:

```python
"""Assemble a WeeklyReport from the per-member math in metrics.py.

Split out of metrics.py, which held both per-member arithmetic and report
assembly. Phase 2 adds pull-coverage dates here and Phase 3 adds selection
logic, so the two halves have different futures.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta

from wtr.core.absence import absence_by_user, absent_days
from wtr.core.calendar import (
    holiday_dates, ignored_reason, monday_of, prior_windows, regular_days,
    week_label, week_window,
)
from wtr.core.metrics import (
    hours_grid, member_row, occurrence_and_average, sunday_hours,
)
from wtr.core.model import (
    CalendarEntry, DeptRow, Deviation, LeaveRecord, LedgerRow, MemberRow,
    RosterEntry, Settings, WeeklyReport,
)
from wtr.core.normalize import build_alias_map
```

`build_report` calls `build_alias_map`, so `wtr.core.normalize` belongs in this top-level block. Keep it at module scope — `normalize.py` imports only from `wtr.core.model`, so there is no circular-import risk, and a function-local import would be a change to a body this step says to move unchanged.

Trim any import the moved code does not actually use — an unused import here is dead weight the linter will flag.

- [ ] **Step 3: Trim `metrics.py`'s imports to what remains**

Remove imports the moved functions took with them. `metrics.py` should still import from `wtr.core.absence` (for `absent_days`) and `wtr.core.model`, but no longer need `defaultdict`, `timedelta`, or the calendar helpers **unless** a remaining function uses them. Verify by reading, then by running the suite.

- [ ] **Step 4: Update the two importers**

`tests/test_metrics_report.py` and `scripts/replay_samples.py` import `build_report` from `wtr.core.metrics`. Point both at `wtr.core.assemble`. Leave `tests/test_metrics_members.py` alone — it imports the per-member functions, which have not moved.

- [ ] **Step 5: Run the suite — the count must be exactly the baseline**

Run: `python -m pytest tests/`
Expected: `144 passed`. **A different number means this was not a pure move.** If anything fails, the move was not clean — fix it rather than adjusting a test.

Also confirm the purity guard still sees six core modules (it asserts the expected module names are present; `assemble.py` is new, so check whether `EXPECTED_MODULES` in `tests/test_core_purity.py` needs `assemble.py` added — if the assertion is `found >= EXPECTED`, a new file is fine, but read it and be sure).

- [ ] **Step 6: Commit**

```bash
git add wtr/core/metrics.py wtr/core/assemble.py tests/test_metrics_report.py scripts/replay_samples.py tests/test_core_purity.py
git commit -m "refactor(core): split report assembly out of metrics

metrics.py held per-member arithmetic and report assembly in one 310-line
module. Phase 2 adds pull-coverage dates to the assembly half and Phase 3 adds
selection logic, so they have different futures. Pure move: build_report's
signature is unchanged and the suite is identical at 144."
```

---

## Task 2: Make the replay compare the rendered workbook

**Files:**
- Modify: `scripts/replay_samples.py`
- Modify: `tests/test_replay_harness.py`

**Interfaces:**
- Consumes: `wtr.core.assemble.build_report`, `wtr.report.excel_writer.write_workbook`.
- Produces: `rendered_member_values(path: Path) -> dict[str, dict[str, float | str | None]]` — reads a workbook the engine wrote and returns the same per-member `{"H","I","J","K","M"}` shape `read_general_report` returns for a sample.

**Why this task exists.** The replay currently compares `m.days_reported` — an engine dataclass field — against the sample sheet. It therefore cannot see any renderer defect. That is exactly how Phase 1's Critical survived eleven task reviews and the replay itself: the model floored Days Reported at zero while the renderer emitted `=I-J`, so Excel recomputed `−0.14`.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_replay_harness.py`:

```python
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
    assert values["slena"]["M"] == NA
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_replay_harness.py::test_rendered_values_come_from_the_workbook_not_the_model -v`
Expected: FAIL — `ImportError: cannot import name 'rendered_member_values'`

- [ ] **Step 3: Implement `rendered_member_values`**

Add to `scripts/replay_samples.py`:

```python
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
    import re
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
    """Read a workbook THIS ENGINE WROTE and return per-member H/I/J/K/M.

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
    skip_rows = set(_formula_rows(ws))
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
        m_cell = ws.cell(row=r, column=13).value
        if m_cell == NA:
            m = NA
        elif isinstance(m_cell, str):
            m = _eval_simple_formula(m_cell, row_values)
        else:
            m = m_cell
        out[name.strip()] = {
            "H": h,
            "I": row_values["I"],
            "J": row_values["J"],
            "K": k,
            "M": m,
        }
    wb.close()
    return out
```

Two more tests, protecting the third formula shape:

```python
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
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_replay_harness.py -v`
Expected: PASS

**Verify `_formula_rows` actually classifies our own workbook.** It was written against the legacy sample sheets. Print the rows it skips for a workbook this engine wrote and confirm they are exactly the department rows plus the Grand Total row — not a member row, and not nothing at all. If it does not classify our output correctly, say so in your report and extend it rather than falling back to a label set.

- [ ] **Step 5: Wire it into the replay and prove it bites**

In `replay()`, after building the report, also write it to a temp workbook and then compare the **model's own values against the rendered values directly**:

```python
rendered = rendered_member_values(tmp_workbook)
lines.extend(f"[renderer] {line}"
             for _, _, line in _diff_entries(produced, rendered))
```

**Compare `produced` against `rendered`, not each of them against `expected`.** The question this check exists to answer is "does the sheet the user opens agree with the model?", and that is a direct two-way comparison. Do **not** compute the two mismatch-sets against `expected` and report the set difference: that suppresses a rendered-vs-expected mismatch on any `(name, key)` where the model *also* mismatches `expected` — which is every cell already carrying one of the documented legacy defects, roughly 94 keys on Jan 25–31 alone. A renderer bug landing on one of those cells would then be invisible everywhere, because the model-vs-sheet line only ever prints the model's value. That is the same "silent mis-evaluation" failure this task removes from the evaluator, reintroduced at the glue layer.

The direct comparison also fixes the rounding false-positives without special handling: `_diff_entries`' `TOLERANCE` absorbs `round(m.average, 4)` against the raw float, and there is no `expected`-side indirection left to manufacture a spurious `[renderer]` line.

Then prove it works: temporarily change the writer's K back to `f"=I{row}-J{row}"`, run the replay, confirm a `[renderer]` line appears for the fully-absent case, and restore. **Report the observed output** — a test that would pass with the defect reintroduced is the failure mode this task fixes.

- [ ] **Step 6: Commit**

```bash
git add scripts/replay_samples.py tests/test_replay_harness.py
git commit -m "feat(replay): compare the rendered workbook, not engine dataclasses

The replay compared m.days_reported against the sample sheet, so it could not
see renderer defects. That is how the unfloored =I-J shipped: the model floored
Days Reported at zero while Excel recomputed -0.14 from the emitted formula.
Now evaluates the writer's own K formula from the sheet's own I and J."
```

---

## Task 3: Browser lifecycle and login

**Files:**
- Create: `wtr/portal/__init__.py` (empty), `wtr/portal/browser.py`, `wtr/portal/login.py`
- Create: `wtr/store/__init__.py` (empty), `wtr/store/creds.py`
- Test: `tests/test_portal_login.py`, `tests/live/__init__.py`, `tests/live/test_portal_live.py`
- Modify: `requirements.txt`, `pytest.ini`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `wtr.portal.browser.PortalBrowser(base: str, headless: bool = True, timeout_ms: int = 30_000)` with `open() -> PortalBrowser`, `new_page() -> Page`, `close() -> None`, attribute `base`. Usable as a context manager.
  - `wtr.portal.login.looks_like_login(html: str) -> bool`
  - `wtr.portal.login.login(browser: PortalBrowser, username: str, password: str) -> None` — raises `LoginFailed` on failure.
  - `wtr.portal.login.LoginFailed(Exception)`
  - `wtr.store.creds.load_password(username: str) -> str` — raises `CredentialMissing`.
  - `wtr.store.creds.CredentialMissing(Exception)`

The login flow is **vendored from the Incident Report Scraper**, verified working against this same portal: go to `{base}/login`, fill the textboxes matched by accessible name `user` and `pass`, click the button named `Sign in`, then confirm the page no longer looks like login.

- [ ] **Step 1: Write the failing tests**

`tests/test_portal_login.py` — these test the pure helpers and the credential lookup, with **no browser**:

```python
from __future__ import annotations

import pytest

from wtr.portal.login import LoginFailed, looks_like_login
from wtr.store.creds import CredentialMissing, load_password


def test_looks_like_login_detects_the_sign_in_page():
    assert looks_like_login('<h2>Sign In</h2><form action="/login">') is True


def test_looks_like_login_is_false_once_the_app_shell_is_present():
    """The post-login shell carries a floating-dropdown nav the login page lacks."""
    assert looks_like_login('<div class="floating-dropdown">Sign in</div>') is False


def test_looks_like_login_handles_empty_input():
    assert looks_like_login("") is False
    assert looks_like_login(None) is False


def test_load_password_raises_a_named_error_when_absent(monkeypatch):
    """A missing credential must fail loudly, not return an empty string that
    then gets typed into a login form."""
    import wtr.store.creds as creds
    monkeypatch.setattr(creds.keyring, "get_password", lambda service, user: None)
    with pytest.raises(CredentialMissing) as exc:
        load_password("nobody")
    assert "keyring" in str(exc.value).lower()


def test_load_password_returns_the_secret_without_logging_it(monkeypatch, capsys):
    import wtr.store.creds as creds
    monkeypatch.setattr(creds.keyring, "get_password", lambda service, user: "s3cret")
    assert load_password("AbdulK") == "s3cret"
    captured = capsys.readouterr()
    assert "s3cret" not in captured.out
    assert "s3cret" not in captured.err


def test_login_failed_is_an_exception():
    assert issubclass(LoginFailed, Exception)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_portal_login.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.portal'`

- [ ] **Step 3: Write the implementation**

`requirements.txt` — append:

```
playwright>=1.40.0
keyring>=24.0.0
```

`pytest.ini` **already exists** with `testpaths`, `python_files` and `addopts = -q`. **Do not overwrite it** — make the two minimal edits: extend `addopts`, and add the `markers` block. Result:

```ini
[pytest]
testpaths = tests
python_files = test_*.py
addopts = -q -m "not live"
markers =
    live: hits the real portal; opt in with -m live
```

Note `addopts` already carries `-q`, so run the suite as plain `python -m pytest tests/`. Adding another `-q` makes pytest doubly quiet and **suppresses the passed-count line**, which makes the count impossible to read.

`requirements.txt` already lists `openpyxl>=3.1.0` and `pytest>=7.4.0`. **Append** to it; do not rewrite it.

`wtr/store/creds.py`:

```python
"""Portal password lookup. Reads the keyring; never writes or logs a secret."""
from __future__ import annotations

import keyring

KEYRING_SERVICE = "ContosoKBScraper-TicketPortal"


class CredentialMissing(Exception):
    """No password in the keyring for this username."""


def load_password(username: str) -> str:
    """Return the portal password for `username` from the Windows keyring.

    Shares the keyring entry the KB and Incident scrapers already use, so the
    user never re-enters it. The value is returned to the caller and never
    written to disk, logged, or included in an exception message.
    """
    password = keyring.get_password(KEYRING_SERVICE, username)
    if not password:
        raise CredentialMissing(
            f"No password in the keyring for {username!r} under service "
            f"{KEYRING_SERVICE!r}. Store one before running.")
    return password
```

`wtr/portal/browser.py`:

```python
"""Playwright lifecycle: one browser, one shared context, a page per caller.

One context means the login cookie is shared, so every adapter can open its own
page without re-authenticating.
"""
from __future__ import annotations

from types import TracebackType

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright


class PortalBrowser:
    def __init__(self, base: str, headless: bool = True, timeout_ms: int = 30_000) -> None:
        self.base = base.rstrip("/")
        self.headless = headless
        self.timeout_ms = timeout_ms
        self._pw = None
        self._browser: Browser | None = None
        self.context: BrowserContext | None = None

    def open(self) -> PortalBrowser:
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(
                headless=self.headless, channel="chrome")
            # accept_downloads is required: the ledger adapter captures an
            # Export CSV download on this context. TLS verification is NOT
            # disabled — we submit real credentials over this connection.
            self.context = self._browser.new_context(accept_downloads=True)
            self.context.set_default_timeout(self.timeout_ms)
        except Exception:
            # When __enter__ raises, Python never calls __exit__, so close()
            # would never run and the driver subprocess would leak. This is a
            # realistic path, not a theoretical one: channel="chrome" needs a
            # real Google Chrome install, separate from `playwright install`.
            self.close()
            raise
        return self

    def new_page(self) -> Page:
        if self.context is None:
            raise RuntimeError("PortalBrowser.open() must be called first")
        page = self.context.new_page()
        page.set_default_timeout(self.timeout_ms)
        return page

    def close(self) -> None:
        for closer in (lambda: self._browser.close() if self._browser else None,
                       lambda: self._pw.stop() if self._pw else None):
            try:
                closer()
            except Exception:
                pass

    def __enter__(self) -> "PortalBrowser":
        return self.open()

    def __exit__(self, exc_type: type[BaseException] | None,
                 exc: BaseException | None, tb: TracebackType | None) -> None:
        self.close()
```

`accept_downloads=True` matters — Task 5 captures the `Export CSV` download.

`wtr/portal/login.py`:

```python
"""Log in to portal.contoso.example once on the shared context.

Vendored from the Incident Report Scraper, verified against this portal.
"""
from __future__ import annotations

import re

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from wtr.portal.browser import PortalBrowser


class LoginFailed(Exception):
    """The portal still shows the sign-in page after submitting credentials."""


def looks_like_login(html: str | None) -> bool:
    """True when the page is still the sign-in form.

    The post-login shell contains a floating-dropdown nav, so its presence is
    the signal that authentication actually took.
    """
    h = (html or "").lower()
    return ("sign in" in h or "/login" in h) and "floating-dropdown" not in h


def login(browser: PortalBrowser, username: str, password: str) -> None:
    """Authenticate on the shared context. Raises LoginFailed on failure.

    The password is used and discarded; it is never logged, and it is not
    included in the exception message.

    Success is judged primarily on the URL leaving /login, not on page text.
    The app is an Angular SPA that routes away from /login once authenticated,
    and a URL is a far stronger signal than a substring: a failed-login
    re-render that says "Log In" rather than "Sign in" would slip past a
    text-only check, `login()` would report success while unauthenticated, and
    every downstream scrape would silently harvest a login page. The HTML
    heuristic is kept as a secondary belt-and-braces check.
    """
    page = browser.new_page()
    try:
        page.goto(f"{browser.base}/login", wait_until="domcontentloaded")
        page.get_by_role("textbox", name=re.compile("user", re.I)).fill(username)
        page.get_by_role("textbox", name=re.compile("pass", re.I)).fill(password)
        page.get_by_role("button", name=re.compile(r"^\s*sign in\s*$", re.I)).click()
        # Wait for a CONDITION, never a fixed sleep. A blind delay is too short
        # under load (the check runs against a pre-render page) and pure tax
        # otherwise — the same reason the table scraper waits for content change.
        try:
            page.wait_for_url(lambda url: "/login" not in url,
                              timeout=browser.timeout_ms)
        except PlaywrightTimeoutError:
            raise LoginFailed(
                f"Still on the sign-in page as {username!r} after "
                f"{browser.timeout_ms} ms.") from None
        if looks_like_login(page.content()):
            raise LoginFailed(
                f"Left /login but the page still looks like the sign-in form "
                f"as {username!r}.")
    finally:
        page.close()
```

`tests/live/__init__.py` — empty. `tests/live/test_portal_live.py`:

```python
"""Opt-in live checks. Deselected by default; run with: pytest -m live"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.live

PORTAL = "https://portal.contoso.example"


def test_login_succeeds_against_the_real_portal():
    from wtr.portal.browser import PortalBrowser
    from wtr.portal.login import login
    from wtr.store.creds import load_password

    username = "AbdulK"
    with PortalBrowser(PORTAL, headless=True) as browser:
        login(browser, username, load_password(username))
        page = browser.new_page()
        page.goto(f"{PORTAL}/dashboard/dynamic", wait_until="domcontentloaded")
        assert "/login" not in page.url
        page.close()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/`
Expected: `150 passed` (144 + 6 new). The live test must be **deselected**, not run — confirm the count does not include it.

Then confirm the live test is reachable when asked for: `python -m pytest -m live --collect-only -q` should list exactly one test. **Do not run it** unless the controller asks — it hits a production portal.

- [ ] **Step 5: Commit**

```bash
git add requirements.txt pytest.ini wtr/portal wtr/store tests/test_portal_login.py tests/live
git commit -m "feat(portal): browser lifecycle, login, and keyring credential lookup

One browser and one shared context so the login cookie serves every adapter.
Login is vendored from the Incident Report Scraper, verified against this
portal. Live checks are marked and deselected by default so no test in the
normal suite touches production."
```

---

## Task 4: Shared table paging helpers

**Files:**
- Create: `wtr/portal/paging.py`
- Test: `tests/test_portal_paging.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `wtr.portal.paging.header_index(headers: Sequence[str]) -> dict[str, int]` — header text → 0-based column index.
  - `wtr.portal.paging.cell(row: Sequence[str], index: Mapping[str, int], name: str, default: str = "") -> str` — read a cell **by header name**, never by position.
  - `wtr.portal.paging.PagerSelectors(next_label: str, by: str)` — frozen dataclass; `by` is `"aria-label"` or `"title"`.
  - `wtr.portal.paging.LEAVES_PAGER`, `wtr.portal.paging.USERS_PAGER`, `wtr.portal.paging.HOLIDAYS_PAGER` — the observed per-page values.

**Why per-page selectors.** Three pages, three separately observed pager labellings — the leaves table's buttons carry `aria-label="Next page"`, while both the holidays and users tables carry `title="Next"`. A single shared assumption breaks on the leaves page. **Every constant must be pinned to a recon line; none may be inferred from a sibling page.** Recon records the holidays pager explicitly as *"different from the leaves page"* — an earlier draft of this plan inferred it from leaves instead and got it wrong, and a hedged test assertion let that through. Column reads go through `cell()` because ledger exports have appeared with 14, 16 and 18 columns.

- [ ] **Step 1: Write the failing tests**

`tests/test_portal_paging.py`:

```python
from __future__ import annotations

import pytest

from wtr.portal.paging import (
    HOLIDAYS_PAGER, LEAVES_PAGER, USERS_PAGER, PagerSelectors, cell, header_index,
)


def test_header_index_maps_trimmed_header_text_to_position():
    idx = header_index(["ID", " Type ", "From Date", "To Date", "User", "Actions"])
    assert idx == {"ID": 0, "Type": 1, "From Date": 2, "To Date": 3,
                   "User": 4, "Actions": 5}


def test_cell_reads_by_name_not_position():
    """Column order must never be assumed — exports have shifted before."""
    idx = header_index(["User", "Type", "From Date"])
    row = ["oakes", "Half Day", "7/20/2026"]
    assert cell(row, idx, "Type") == "Half Day"
    assert cell(row, idx, "User") == "oakes"


def test_cell_returns_the_default_for_a_missing_header():
    idx = header_index(["User"])
    assert cell(["oakes"], idx, "Department", default="?") == "?"


def test_cell_returns_the_default_for_a_short_row():
    """A row with fewer cells than headers must not raise IndexError."""
    idx = header_index(["User", "Type"])
    assert cell(["oakes"], idx, "Type", default="-") == "-"


def test_cell_strips_whitespace():
    idx = header_index(["Type"])
    assert cell(["  Half Day  "], idx, "Type") == "Half Day"


def test_each_pager_matches_exactly_what_recon_observed():
    """All three are pinned to an observed value — none may be inferred.

    A wrong pager is SILENT: the button is simply not found, pagination stops
    after page one, and the harvest looks successful with a fraction of the rows.

    Sources, docs/recon/2026-07-29-portal-recon.md:
      line  98 — leaves   /timeledger/user-holidays : aria-label "Next page"
      line 111 — holidays /timeledger/holidays      : title "Next"  (explicitly
                 recorded as *different from the leaves page*)
      line 136 — users    /admin/users              : title "Next"
    """
    assert LEAVES_PAGER == PagerSelectors(next_label="Next page", by="aria-label")
    assert HOLIDAYS_PAGER == PagerSelectors(next_label="Next", by="title")
    assert USERS_PAGER == PagerSelectors(next_label="Next", by="title")


def test_leaves_pages_differently_from_the_other_two():
    """The distinction that makes per-page adapters necessary at all.

    Holidays and users happen to share a shape; leaves does not. Asserting the
    inequality directly means a future edit that collapses them into one shared
    constant fails here instead of silently truncating a harvest.
    """
    assert LEAVES_PAGER != HOLIDAYS_PAGER
    assert LEAVES_PAGER.selector() != USERS_PAGER.selector()
    assert HOLIDAYS_PAGER == USERS_PAGER


def test_pager_selector_builds_a_playwright_selector():
    assert LEAVES_PAGER.selector() == 'button[aria-label="Next page"]'
    assert USERS_PAGER.selector() == 'button[title="Next"]'
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_portal_paging.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.portal.paging'`

- [ ] **Step 3: Write the implementation**

`wtr/portal/paging.py`:

```python
"""Shared table helpers for the portal's Angular data tables.

Two hard-won rules from recon:

1. Pager selectors differ per page. The leaves table's buttons carry
   aria-label="Next page"; the users table's carry title="Next". A single
   shared assumption silently fails on one of them.
2. Read cells by HEADER NAME, never by position. Ledger exports have appeared
   with 14, 16 and 18 columns and differing extras.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass


def header_index(headers: Sequence[str]) -> dict[str, int]:
    """Map trimmed header text to its 0-based column index."""
    return {str(h).strip(): i for i, h in enumerate(headers) if str(h).strip()}


def cell(row: Sequence[str], index: Mapping[str, int], name: str,
         default: str = "") -> str:
    """Read one cell by header name. Returns `default` if absent or short."""
    i = index.get(name)
    if i is None or i >= len(row):
        return default
    value = row[i]
    return str(value).strip() if value is not None else default


@dataclass(frozen=True)
class PagerSelectors:
    """How one page's pagination buttons are labelled."""

    next_label: str
    by: str          # "aria-label" or "title"

    def selector(self) -> str:
        return f'button[{self.by}="{self.next_label}"]'


LEAVES_PAGER = PagerSelectors(next_label="Next page", by="aria-label")
USERS_PAGER = PagerSelectors(next_label="Next", by="title")
HOLIDAYS_PAGER = PagerSelectors(next_label="Next", by="title")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/`
Expected: `157 passed`

- [ ] **Step 5: Commit**

```bash
git add wtr/portal/paging.py tests/test_portal_paging.py
git commit -m "feat(portal): shared table helpers with per-page pager selectors

The leaves table pages by aria-label, the users table by title; one shared
assumption breaks on one of them. Cells are read by header name because ledger
exports have appeared with 14, 16 and 18 columns."
```

---

## Task 5: Ledger adapter — report 84 and its CSV export

**Files:**
- Create: `wtr/portal/ledger.py`
- Test: `tests/test_portal_ledger.py`, `tests/fixtures/portal/ledger_export.csv`
- Modify: `tests/live/test_portal_live.py`

**Interfaces:**
- Consumes: `PortalBrowser`, `wtr.core.normalize.rows_from_dicts`.
- Produces:
  - `wtr.portal.ledger.REPORT_YTD = "Time Ledger Review (YTD)"`, `REPORT_LAST_YEAR = "Time Ledger Review (Last Year)"`
  - `wtr.portal.ledger.parse_ledger_csv(path: Path) -> tuple[list[LedgerRow], list[Deviation]]`
  - `wtr.portal.ledger.needs_last_year(monday: date) -> bool`
  - `wtr.portal.ledger.export_report(browser, report_name: str, download_dir: Path) -> Path`
  - `wtr.portal.ledger.fetch_ledger(browser, monday: date, download_dir: Path) -> tuple[list[LedgerRow], list[Deviation], list[dict[str, str]]]` — rows, deviations, and the raw dict records for the workbook's `export` sheet.

**Observed mechanics.** `/reports/custom` → type the report name into `input[placeholder="Search by description"]` → click `button:has-text("Search")` → on the matching row click `button[title="View Data"]` (**siblings are `Edit` and `Delete` — never touch those**) → wait for `Loading...` to clear → click `button:has-text("Export CSV")` → capture the download. The export writes the **full set**, not the visible page: 36,930 lines for 36,929 rows. Header is `Client,SupportId,TfsId,UserName,SupportDesc,TimeDesc,SupportCategory,TimeTask,DURATION,BILLABLE,DONOT_BILL,ID,TASK_DATE,AssignedTo,CSQAOwner,CategoryBillable` — **no `Department`**, which is why the roster supplies it.

- [ ] **Step 1: Write the failing tests**

Create `tests/fixtures/portal/ledger_export.csv` with the real header and four rows, one of them carrying the literal `null` DURATION observed in the February export:

```
Client,SupportId,TfsId,UserName,SupportDesc,TimeDesc,SupportCategory,TimeTask,DURATION,BILLABLE,DONOT_BILL,ID,TASK_DATE,AssignedTo,CSQAOwner,CategoryBillable
Tailspin Toys,71682,,dallas.brooks,Tailspin Toys cloud migration,Migration,SaaS Cloud Management,Migration,5.48,NO,False,486117,2026-01-26T00:00:00,dallas.brooks,finley,False
Litware,56685,,yardley,STP Issues,Coding,Bug,Coding,4.5,NO,False,487017,2026-01-27T00:00:00,yardley,fenwick,False
Contoso,68061,,tremont,SF Training,Training,Task,Training,null,NO,False,486115,2026-02-03T00:00:00,tremont,null,False
Woodgrove Bank,68157,13930,xavier,Payment gateway config,Coding,Config Script,Coding,4.5,YES,False,487018,2026-01-31T00:00:00,xavier,fenwick,False
```

`tests/test_portal_ledger.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_portal_ledger.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.portal.ledger'`

- [ ] **Step 3: Write the implementation**

`wtr/portal/ledger.py`:

```python
"""Pull the time ledger from custom report 84 via its CSV export.

Observed mechanics (docs/recon/2026-07-29-portal-recon.md):
  /reports/custom -> search by description -> the row's "View Data" action ->
  wait for the modal to load -> "Export CSV" -> capture the download.

Export CSV writes the FULL result set, not the visible page: a YTD pull was
36,930 lines for 36,929 rows. The modal's other row actions are Edit and
Delete; only View Data is ever clicked.
"""
from __future__ import annotations

import csv
import time
from datetime import date
from pathlib import Path

from playwright.sync_api import Page

from wtr.core.calendar import monday_of, prior_windows
from wtr.core.model import Deviation, LedgerRow
from wtr.core.normalize import rows_from_dicts
from wtr.portal.browser import PortalBrowser

REPORT_YTD = "Time Ledger Review (YTD)"
REPORT_LAST_YEAR = "Time Ledger Review (Last Year)"


def read_raw_records(path: Path) -> list[dict[str, str]]:
    """Read the export as dicts, keyed by header name.

    utf-8-sig strips the BOM the portal's CSV carries.
    """
    with Path(path).open(newline="", encoding="utf-8-sig") as fh:
        return [dict(r) for r in csv.DictReader(fh) if any(v for v in r.values())]


def parse_ledger_csv(path: Path) -> tuple[list[LedgerRow], list[Deviation]]:
    """Parse an exported CSV into LedgerRows plus anything questionable."""
    return rows_from_dicts(read_raw_records(path))


def needs_last_year(monday: date) -> bool:
    """True when any of the three prior windows falls in an earlier year.

    A YTD report cannot reach December, so a January run needs the Last Year
    report stitched in or the O/P/Q history columns are silently short.
    """
    monday = monday_of(monday)
    return any(w[0].year < monday.year for w in prior_windows(monday, count=3))


def _open_report(page: Page, base: str, report_name: str) -> None:
    """Search for the report and open its data modal via View Data only."""
    page.goto(f"{base}/reports/custom", wait_until="domcontentloaded")
    page.locator('input[placeholder="Search by description"]').fill(report_name)
    page.locator('button:has-text("Search")').first.click()
    row = page.locator("tr", has_text=report_name).first
    row.locator('button[title="View Data"]').click()
    page.get_by_text("Loading...").first.wait_for(state="hidden", timeout=300_000)


def export_report(browser: PortalBrowser, report_name: str,
                  download_dir: Path) -> Path:
    """Open a report and capture its Export CSV download. Returns the saved path.

    Retries the open once: Reports/84/execute was observed returning 500 then
    200 on an immediate retry.
    """
    download_dir = Path(download_dir)
    download_dir.mkdir(parents=True, exist_ok=True)
    page = browser.new_page()
    try:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                _open_report(page, browser.base, report_name)
                break
            except Exception as exc:            # noqa: BLE001 - retry then re-raise
                last_error = exc
                time.sleep(2 * (attempt + 1))
        else:
            raise RuntimeError(
                f"Could not open report {report_name!r} after 3 attempts: "
                f"{type(last_error).__name__}: {last_error}")

        with page.expect_download(timeout=180_000) as info:
            page.locator('button:has-text("Export CSV")').first.click()
        target = download_dir / f"{report_name}.csv"
        info.value.save_as(target)
        if not target.exists() or target.stat().st_size == 0:
            raise RuntimeError(f"Export CSV produced no data for {report_name!r}")
        return target
    finally:
        page.close()


def fetch_ledger(browser: PortalBrowser, monday: date, download_dir: Path
                 ) -> tuple[list[LedgerRow], list[Deviation], list[dict[str, str]]]:
    """Pull the ledger for `monday`'s four-week span.

    Adds the Last Year report only when the window crosses January, which is
    what stops a January run from reporting short history.
    """
    reports = [REPORT_YTD]
    if needs_last_year(monday):
        reports.append(REPORT_LAST_YEAR)

    rows: list[LedgerRow] = []
    deviations: list[Deviation] = []
    records: list[dict[str, str]] = []
    for name in reports:
        path = export_report(browser, name, download_dir)
        raw = read_raw_records(path)
        r, d = rows_from_dicts(raw)
        rows.extend(r)
        deviations.extend(d)
        records.extend(raw)
    return rows, deviations, records
```

Append to `tests/live/test_portal_live.py`:

```python
def test_ytd_export_downloads_the_full_set(tmp_path):
    from wtr.portal.browser import PortalBrowser
    from wtr.portal.ledger import REPORT_YTD, export_report, read_raw_records
    from wtr.portal.login import login
    from wtr.store.creds import load_password

    username = "AbdulK"
    with PortalBrowser(PORTAL, headless=True) as browser:
        login(browser, username, load_password(username))
        path = export_report(browser, REPORT_YTD, tmp_path)
    records = read_raw_records(path)
    # A YTD pull was 36,929 rows during recon; assert it is a full set, not a page.
    assert len(records) > 1_000
    assert "TASK_DATE" in records[0]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/`
Expected: `163 passed` (live still deselected)

- [ ] **Step 5: Commit**

```bash
git add wtr/portal/ledger.py tests/test_portal_ledger.py tests/fixtures/portal/ledger_export.csv tests/live/test_portal_live.py
git commit -m "feat(portal): pull the ledger from report 84 via Export CSV

Export CSV writes the full result set rather than the visible page. Only the
View Data row action is ever clicked; its siblings are Edit and Delete. The
Last Year report is added only when the four-week window crosses January,
which is what stops a January run reporting short history."
```

---

## Task 6: Leaves adapter

**Files:**
- Create: `wtr/portal/leaves.py`
- Test: `tests/test_portal_leaves.py`

**Interfaces:**
- Consumes: `PortalBrowser`, `paging.LEAVES_PAGER`, `header_index`, `cell`.
- Produces:
  - `wtr.portal.leaves.parse_leave_rows(rows: Sequence[Sequence[str]], headers: Sequence[str]) -> tuple[list[LeaveRecord], list[Deviation]]`
  - `wtr.portal.leaves.parse_portal_date(text: str) -> date` — `M/D/YYYY`
  - `wtr.portal.leaves.fetch_leaves(browser) -> tuple[list[LeaveRecord], list[Deviation]]`

**Observed facts.** `/timeledger/user-holidays`, columns `ID | Type | From Date | To Date | User | Actions`, **819 records**, sorted newest-ID-first, no status column (every record is a fact), types exactly `Leave` / `Half Day` / `Sick`, dates `M/D/YYYY`, ranges span up to 12 days and cross month boundaries. `User` is the **portal username** — the same key the ledger uses, so no name mapping.

- [ ] **Step 1: Write the failing tests**

`tests/test_portal_leaves.py`:

```python
from __future__ import annotations

from datetime import date

import pytest

from wtr.portal.leaves import parse_leave_rows, parse_portal_date

HEADERS = ["ID", "Type", "From Date", "To Date", "User", "Actions"]
ROWS = [
    ["897", "Leave", "7/24/2026", "7/24/2026", "brennan.morgan", ""],
    ["895", "Leave", "7/27/2026", "8/7/2026", "quinlan", ""],
    ["894", "Half Day", "7/20/2026", "7/20/2026", "oakes", ""],
    ["880", "Sick", "6/2/2026", "6/3/2026", "tremont", ""],
]


def test_parse_portal_date_reads_the_m_d_yyyy_format():
    assert parse_portal_date("7/24/2026") == date(2026, 7, 24)
    assert parse_portal_date("12/1/2026") == date(2026, 12, 1)


def test_parse_portal_date_rejects_junk():
    with pytest.raises(ValueError):
        parse_portal_date("2026-07-24")


def test_all_three_leave_types_parse():
    records, devs = parse_leave_rows(ROWS, HEADERS)
    assert devs == []
    assert sorted({r.leave_type for r in records}) == ["Half Day", "Leave", "Sick"]


def test_a_multi_day_range_crossing_a_month_is_preserved():
    """quinlan's real record runs 7/27 to 8/7 — the engine expands it per day."""
    records, _ = parse_leave_rows(ROWS, HEADERS)
    quinlan = next(r for r in records if r.user == "quinlan")
    assert quinlan.from_date == date(2026, 7, 27)
    assert quinlan.to_date == date(2026, 8, 7)


def test_the_user_column_is_the_portal_username():
    """Same key as the ledger's UserName, so no full-name mapping is needed."""
    records, _ = parse_leave_rows(ROWS, HEADERS)
    assert "brennan.morgan" in {r.user for r in records}


def test_an_unparseable_date_is_flagged_and_the_row_skipped():
    bad = ROWS + [["999", "Leave", "not-a-date", "7/1/2026", "xavier", ""]]
    records, devs = parse_leave_rows(bad, HEADERS)
    assert "xavier" not in {r.user for r in records}
    assert [d.kind for d in devs] == ["bad_leave_date"]


def test_a_blank_user_is_flagged_and_the_row_skipped():
    bad = ROWS + [["998", "Leave", "7/1/2026", "7/1/2026", "", ""]]
    records, devs = parse_leave_rows(bad, HEADERS)
    assert len(records) == 4
    assert [d.kind for d in devs] == ["missing_leave_user"]


def test_columns_are_read_by_name_so_a_reordered_table_still_parses():
    reordered_headers = ["User", "To Date", "From Date", "Type", "ID", "Actions"]
    reordered = [["oakes", "7/20/2026", "7/20/2026", "Half Day", "894", ""]]
    records, devs = parse_leave_rows(reordered, reordered_headers)
    assert devs == []
    assert records[0].user == "oakes" and records[0].leave_type == "Half Day"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_portal_leaves.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.portal.leaves'`

- [ ] **Step 3: Write the implementation**

`wtr/portal/leaves.py`:

```python
"""Read individual leave records from /timeledger/user-holidays.

Observed: columns ID | Type | From Date | To Date | User | Actions, 819 records,
sorted newest-ID-first, dates M/D/YYYY, types exactly Leave / Half Day / Sick.

There is NO status column — the portal has no approved/pending/rejected, so
every record is a fact and all of them count. `User` is the portal username,
the same key the ledger uses, so no full-name mapping is needed.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

from wtr.core.model import Deviation, LeaveRecord
from wtr.portal.browser import PortalBrowser
from wtr.portal.paging import LEAVES_PAGER, cell, header_index
from wtr.portal.table import read_all_rows

LEAVES_PATH = "/timeledger/user-holidays"


def parse_portal_date(text: str) -> date:
    """Parse the portal's M/D/YYYY. Raises ValueError on anything else."""
    return datetime.strptime(str(text).strip(), "%m/%d/%Y").date()


def parse_leave_rows(rows: Sequence[Sequence[str]], headers: Sequence[str]
                     ) -> tuple[list[LeaveRecord], list[Deviation]]:
    """Turn scraped table rows into LeaveRecords, flagging anything unusable."""
    index = header_index(headers)
    records: list[LeaveRecord] = []
    deviations: list[Deviation] = []
    for row in rows:
        record_id = cell(row, index, "ID", default="?")
        user = cell(row, index, "User")
        if not user:
            deviations.append(Deviation(
                "missing_leave_user", f"leave {record_id}",
                "blank User on the leave row; skipped"))
            continue
        try:
            start = parse_portal_date(cell(row, index, "From Date"))
            end = parse_portal_date(cell(row, index, "To Date"))
        except ValueError as exc:
            deviations.append(Deviation(
                "bad_leave_date", f"{user} leave {record_id}",
                f"{exc}; row skipped"))
            continue
        records.append(LeaveRecord(
            user=user, leave_type=cell(row, index, "Type"),
            from_date=start, to_date=end))
    return records, deviations


def fetch_leaves(browser: PortalBrowser) -> tuple[list[LeaveRecord], list[Deviation]]:
    """Page the whole leaves table and parse it."""
    page = browser.new_page()
    try:
        page.goto(f"{browser.base}{LEAVES_PATH}", wait_until="domcontentloaded")
        headers, rows = read_all_rows(page, key_header="ID", pager=LEAVES_PAGER)
    finally:
        page.close()
    return parse_leave_rows(rows, headers)
```

Note this imports `read_all_rows` from `wtr.portal.table`, which Task 7 creates. **Write Task 7 before running `fetch_leaves`** — the parse tests above do not touch it, so Step 4 passes regardless.

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_portal_leaves.py -v`
Expected: PASS. Then `python -m pytest tests/` → `171 passed`.

If the suite errors on collecting `tests/test_portal_leaves.py` because `wtr.portal.table` does not exist yet, move the `read_all_rows` import inside `fetch_leaves` as a local import and note it in your report — the parse functions must be testable before the scraping helper exists.

- [ ] **Step 5: Commit**

```bash
git add wtr/portal/leaves.py tests/test_portal_leaves.py
git commit -m "feat(portal): read individual leave records

The portal has no status column, so every record is a fact and all of them
count. The User column is the portal username, the same key the ledger uses,
so no full-name mapping is needed."
```

---

## Task 7: Generic table scraper

**Files:**
- Create: `wtr/portal/table.py`
- Test: `tests/test_portal_table.py`

**Interfaces:**
- Consumes: `paging.PagerSelectors`.
- Produces: `wtr.portal.table.read_all_rows(page, *, key_header: str, pager: PagerSelectors, rows_per_page: str = "100", max_pages: int = 40, adapter: str = "playwright") -> tuple[list[str], list[list[str]]]` — headers and all rows across every page.
  - `adapter="fake"` lets the paging loop be tested against a stand-in object with no browser; the default drives a real Playwright `Page`. Tasks 6, 8 and 9 all call it with the default and never pass `adapter`.

**Two rules this must obey**, both learned by breaking them during recon:
1. Set rows-per-page with Playwright's `select_option`, never by assigning `select.value` and dispatching a synthetic `change` — that made the pager vanish from the DOM entirely.
2. Advance pages by **waiting for the first row's key to change**, not a fixed sleep. A fixed delay silently re-reads page 1 and the harvest ends up 100 of 819 rows.

- [ ] **Step 1: Write the failing tests**

`tests/test_portal_table.py` — tests the paging *logic* against a fake page object, with no browser:

```python
from __future__ import annotations

import pytest

from wtr.portal.paging import LEAVES_PAGER
from wtr.portal.table import read_all_rows


class FakePage:
    """Minimal stand-in exercising the paging loop without a browser."""

    def __init__(self, pages, next_enabled_for=None):
        self.pages = pages
        self.page_no = 0
        self.select_calls = []
        self.next_clicks = 0
        self._next_enabled_for = (next_enabled_for
                                  if next_enabled_for is not None
                                  else len(pages) - 1)

    # -- the surface read_all_rows uses
    def table_headers(self):
        return ["ID", "Type", "User"]

    def table_rows(self):
        return self.pages[self.page_no]

    def select_rows_per_page(self, value):
        self.select_calls.append(value)

    def next_enabled(self):
        return self.page_no < self._next_enabled_for

    def click_next(self):
        self.next_clicks += 1
        self.page_no += 1


def test_reads_every_page_and_stops_when_next_is_disabled():
    pages = [[["1", "Leave", "a"]], [["2", "Sick", "b"]], [["3", "Leave", "c"]]]
    headers, rows = read_all_rows(FakePage(pages), key_header="ID",
                                  pager=LEAVES_PAGER, adapter="fake")
    assert headers == ["ID", "Type", "User"]
    assert [r[0] for r in rows] == ["1", "2", "3"]


def test_sets_rows_per_page_before_reading():
    page = FakePage([[["1", "Leave", "a"]]])
    read_all_rows(page, key_header="ID", pager=LEAVES_PAGER, adapter="fake")
    assert page.select_calls == ["100"]


def test_deduplicates_by_key_so_a_stuck_pager_cannot_double_count():
    """If the pager reports enabled but the content never changes, the same rows
    must not be harvested twice."""
    stuck = [[["1", "Leave", "a"]], [["1", "Leave", "a"]]]
    _, rows = read_all_rows(FakePage(stuck, next_enabled_for=1),
                            key_header="ID", pager=LEAVES_PAGER, adapter="fake")
    assert [r[0] for r in rows] == ["1"]


def test_raises_when_the_key_header_is_absent():
    class NoKey(FakePage):
        def table_headers(self):
            return ["Type", "User"]

    with pytest.raises(KeyError, match="ID"):
        read_all_rows(NoKey([[["Leave", "a"]]]), key_header="ID",
                      pager=LEAVES_PAGER, adapter="fake")


def test_raises_at_max_pages_rather_than_silently_truncating():
    """Hitting the cap while the pager still offers more pages is data loss.

    Concrete scenario: if select_rows_per_page silently fails and the table
    falls back to 10 rows a page, the 819-record leaves table needs 82 pages.
    Returning 40 pages' worth with no signal would look like a clean harvest
    of less than half the data — the exact silent-truncation failure this
    module exists to prevent. Raise instead.
    """
    always_more = [[[str(i), "Leave", "x"]] for i in range(50)]
    with pytest.raises(RuntimeError, match="max_pages"):
        read_all_rows(FakePage(always_more, next_enabled_for=99),
                      key_header="ID", pager=LEAVES_PAGER,
                      adapter="fake", max_pages=3)


def test_does_not_raise_when_the_last_page_lands_exactly_on_the_cap():
    """Exhausting the table on the final allowed page is a complete harvest."""
    pages = [[[str(i), "Leave", "x"]] for i in range(3)]
    _, rows = read_all_rows(FakePage(pages), key_header="ID",
                            pager=LEAVES_PAGER, adapter="fake", max_pages=3)
    assert [r[0] for r in rows] == ["0", "1", "2"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_portal_table.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.portal.table'`

- [ ] **Step 3: Write the implementation**

`wtr/portal/table.py`:

```python
"""Read an entire paginated Angular data table.

Two rules, both learned by breaking them during recon:

1. Set rows-per-page with Playwright's select_option, NEVER by assigning
   select.value plus a synthetic change event. Doing the latter made the
   pagination controls vanish from the DOM entirely.
2. Advance by waiting for the first row's key to CHANGE, not by sleeping. A
   fixed delay silently re-reads page 1, and a harvest ends up with 100 of 819
   rows while looking like it succeeded.

`adapter="fake"` lets the paging loop be tested against a stand-in object with
no browser; the default path drives a real Playwright Page.
"""
from __future__ import annotations

from typing import Any

from wtr.portal.paging import PagerSelectors, header_index

SETTLE_MS = 250
MAX_WAIT_MS = 12_000


class _PlaywrightAdapter:
    """Wraps a Playwright Page in the small surface the paging loop needs."""

    def __init__(self, page: Any, pager: PagerSelectors) -> None:
        self.page = page
        self.pager = pager

    def table_headers(self) -> list[str]:
        return self.page.eval_on_selector_all(
            "table thead th", "els => els.map(e => e.textContent.trim())")

    def table_rows(self) -> list[list[str]]:
        return self.page.eval_on_selector_all(
            "table tbody tr",
            "els => els.map(tr => Array.from(tr.querySelectorAll('td'))"
            ".map(td => td.textContent.trim()))")

    def select_rows_per_page(self, value: str) -> None:
        # select_option dispatches trusted events; a synthetic change does not.
        select = self.page.locator("select").first
        if select.count():
            select.select_option(value)
            self.page.wait_for_timeout(1_500)

    def next_enabled(self) -> bool:
        btn = self.page.locator(self.pager.selector()).first
        return bool(btn.count()) and btn.is_enabled()

    def click_next(self) -> None:
        self.page.locator(self.pager.selector()).first.click()


def read_all_rows(page: Any, *, key_header: str, pager: PagerSelectors,
                  rows_per_page: str = "100", max_pages: int = 40,
                  adapter: str = "playwright") -> tuple[list[str], list[list[str]]]:
    """Return (headers, all rows) across every page of one table."""
    view = page if adapter == "fake" else _PlaywrightAdapter(page, pager)

    view.select_rows_per_page(rows_per_page)
    headers = view.table_headers()
    index = header_index(headers)
    if key_header not in index:
        raise KeyError(
            f"table has no {key_header!r} column; found {sorted(index)}")
    key_at = index[key_header]

    seen: set[str] = set()
    collected: list[list[str]] = []
    exhausted = False
    for _ in range(max_pages):
        for row in view.table_rows():
            if key_at >= len(row):
                continue
            key = str(row[key_at]).strip()
            if key and key not in seen:
                seen.add(key)
                collected.append(list(row))

        if not view.next_enabled():
            exhausted = True
            break
        before = _first_key(view, key_at)
        view.click_next()
        if adapter != "fake" and not _wait_for_change(view, key_at, before):
            exhausted = True            # content never changed: stop, don't loop
            break

    if not exhausted:
        # Never return a partial harvest that looks complete. If rows-per-page
        # silently failed and the table fell back to 10 a page, the 819-record
        # leaves table would need 82 pages — handing back 40 pages' worth with
        # no signal is the silent truncation this module exists to prevent.
        raise RuntimeError(
            f"stopped at max_pages={max_pages} with {len(collected)} row(s) "
            f"while the pager still offered more; the harvest is incomplete")
    return headers, collected


def _first_key(view: Any, key_at: int) -> str | None:
    rows = view.table_rows()
    if not rows or key_at >= len(rows[0]):
        return None
    return str(rows[0][key_at]).strip()


def _wait_for_change(view: Any, key_at: int, before: str | None) -> bool:
    """Poll until the first row's key differs. True if it changed in time."""
    waited = 0
    while waited < MAX_WAIT_MS:
        if _first_key(view, key_at) != before:
            return True
        view.page.wait_for_timeout(SETTLE_MS)
        waited += SETTLE_MS
    return False
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/`
Expected: `176 passed`

- [ ] **Step 5: Commit**

```bash
git add wtr/portal/table.py tests/test_portal_table.py
git commit -m "feat(portal): generic paginated table reader

Sets rows-per-page via select_option because a synthetic change event made the
pager vanish from the DOM during recon, and advances by waiting for the first
row's key to change because a fixed delay silently re-reads page one."
```

---

## Task 8: Holidays adapter

**Files:**
- Create: `wtr/portal/holidays.py`
- Test: `tests/test_portal_holidays.py`

**Interfaces:**
- Consumes: `PortalBrowser`, `read_all_rows`, `HOLIDAYS_PAGER`, `header_index`, `cell`, `parse_portal_date`.
- Produces:
  - `wtr.portal.holidays.parse_calendar_rows(rows, headers) -> tuple[list[CalendarEntry], list[Deviation]]`
  - `wtr.portal.holidays.fetch_holidays(browser) -> tuple[list[CalendarEntry], list[Deviation]]`

**Observed facts.** `/timeledger/holidays`, columns `Id | Name | Type | Date | Location | Actions`, **50 records** spanning 2019-10-05 → 2026-08-14. Types `Holiday` (48) and `Working Day` (2). Locations `Offshore` (42), `Onshore` (3), `Karachi` (5). Includes a junk row named `jhkhjkhjk4` on an Onshore Thursday in Dec 2025 — the location filter excludes it, and the engine now reports rejected entries rather than dropping them.

- [ ] **Step 1: Write the failing tests**

`tests/test_portal_holidays.py`:

```python
from __future__ import annotations

from datetime import date

from wtr.portal.holidays import parse_calendar_rows

HEADERS = ["Id", "Name", "Type", "Date", "Location", "Actions"]
ROWS = [
    ["56", "Kashmir Day", "Holiday", "2/5/2026", "Offshore", ""],
    ["65", "14th August", "Holiday", "8/14/2026", "Offshore", ""],
    ["12", "Saturday overtime November", "Working Day", "11/16/2019", "Karachi", ""],
    ["41", "jhkhjkhjk4", "Holiday", "12/11/2025", "Onshore", ""],
]


def test_all_four_rows_parse_including_the_junk_one():
    """The junk row is NOT filtered here — the engine's location filter handles
    it and reports it, so the adapter must not silently drop data."""
    entries, devs = parse_calendar_rows(ROWS, HEADERS)
    assert devs == []
    assert len(entries) == 4
    assert "jhkhjkhjk4" in {e.name for e in entries}


def test_both_entry_types_are_preserved_verbatim():
    entries, _ = parse_calendar_rows(ROWS, HEADERS)
    assert sorted({e.entry_type for e in entries}) == ["Holiday", "Working Day"]


def test_all_three_locations_are_preserved_verbatim():
    """Case must be preserved exactly — the engine matches location exactly and
    reports a mismatch rather than guessing."""
    entries, _ = parse_calendar_rows(ROWS, HEADERS)
    assert sorted({e.location for e in entries}) == ["Karachi", "Offshore", "Onshore"]


def test_kashmir_day_parses_to_the_date_that_makes_regular_days_3_86():
    entries, _ = parse_calendar_rows(ROWS, HEADERS)
    kashmir = next(e for e in entries if e.name == "Kashmir Day")
    assert kashmir.day == date(2026, 2, 5)


def test_a_bad_date_is_flagged_and_the_row_skipped():
    bad = ROWS + [["99", "Broken", "Holiday", "not-a-date", "Offshore", ""]]
    entries, devs = parse_calendar_rows(bad, HEADERS)
    assert "Broken" not in {e.name for e in entries}
    assert [d.kind for d in devs] == ["bad_calendar_date"]


def test_columns_are_read_by_name():
    reordered_headers = ["Location", "Date", "Type", "Name", "Id", "Actions"]
    reordered = [["Offshore", "2/5/2026", "Holiday", "Kashmir Day", "56", ""]]
    entries, devs = parse_calendar_rows(reordered, reordered_headers)
    assert devs == []
    assert entries[0].name == "Kashmir Day" and entries[0].location == "Offshore"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_portal_holidays.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.portal.holidays'`

- [ ] **Step 3: Write the implementation**

`wtr/portal/holidays.py`:

```python
"""Read the company calendar from /timeledger/holidays.

Observed: columns Id | Name | Type | Date | Location | Actions, 50 records
spanning 2019-10-05 to 2026-08-14. Types Holiday and Working Day. Locations
Offshore, Onshore and Karachi.

This adapter filters NOTHING. The engine applies the location filter and now
reports every rejected entry as a deviation — a mis-cased "OFFSHORE" would
otherwise silently leave Regular Days at 4.86 instead of 3.86 and shift every
average ~20%. Preserve the text exactly as the portal gives it.
"""
from __future__ import annotations

from collections.abc import Sequence

from wtr.core.model import CalendarEntry, Deviation
from wtr.portal.browser import PortalBrowser
from wtr.portal.leaves import parse_portal_date
from wtr.portal.paging import HOLIDAYS_PAGER, cell, header_index

HOLIDAYS_PATH = "/timeledger/holidays"


def parse_calendar_rows(rows: Sequence[Sequence[str]], headers: Sequence[str]
                        ) -> tuple[list[CalendarEntry], list[Deviation]]:
    """Turn scraped rows into CalendarEntries, preserving type and location text."""
    index = header_index(headers)
    entries: list[CalendarEntry] = []
    deviations: list[Deviation] = []
    for row in rows:
        entry_id = cell(row, index, "Id", default="?")
        name = cell(row, index, "Name")
        try:
            day = parse_portal_date(cell(row, index, "Date"))
        except ValueError as exc:
            deviations.append(Deviation(
                "bad_calendar_date", f"calendar {entry_id} {name!r}",
                f"{exc}; row skipped"))
            continue
        entries.append(CalendarEntry(
            name=name, entry_type=cell(row, index, "Type"), day=day,
            location=cell(row, index, "Location")))
    return entries, deviations


def fetch_holidays(browser: PortalBrowser
                   ) -> tuple[list[CalendarEntry], list[Deviation]]:
    """Read the whole calendar table and parse it."""
    from wtr.portal.table import read_all_rows

    page = browser.new_page()
    try:
        page.goto(f"{browser.base}{HOLIDAYS_PATH}", wait_until="domcontentloaded")
        headers, rows = read_all_rows(page, key_header="Id", pager=HOLIDAYS_PAGER)
    finally:
        page.close()
    return parse_calendar_rows(rows, headers)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/`
Expected: `182 passed`

- [ ] **Step 5: Commit**

```bash
git add wtr/portal/holidays.py tests/test_portal_holidays.py
git commit -m "feat(portal): read the company holiday calendar

Filters nothing and preserves type and location text verbatim. The engine
applies the location filter and reports rejected entries, so a mis-cased
location surfaces instead of silently shifting every average ~20%."
```

---

## Task 9: Roster adapter, Contoso-only

**Files:**
- Create: `wtr/portal/roster.py`
- Test: `tests/test_portal_roster.py`

**Interfaces:**
- Consumes: `PortalBrowser`, `read_all_rows`, `USERS_PAGER`, `header_index`, `cell`.
- Produces:
  - `wtr.portal.roster.CONTOSO = "Contoso"`
  - `wtr.portal.roster.PortalUser(username: str, display_name: str, organization: str, active: bool)` — frozen dataclass.
  - `wtr.portal.roster.parse_user_rows(rows, headers) -> tuple[list[PortalUser], list[Deviation]]` — **Contoso only**.
  - `wtr.portal.roster.fetch_users(browser) -> tuple[list[PortalUser], list[Deviation]]`

**Observed facts.** `/admin/users`, 14 columns `Username | Name | Organization | Email | Admin | Project Admin | Active | External | Forced Project | Default Query | Notifications | Last Login | Created By | Actions`. **298 active users across 30 organisations, 78 of them Contoso.** There is **no Organization filter** on the table, so filtering is client-side. **`Department` is NOT on this page** — it lives only behind the per-user Edit form, which this task does **not** open.

**Safety.** The row actions are `Edit User` and `Delete User`. This task clicks **neither**. It reads the list only. Every row is checked for `Organization == "Contoso"` before being retained.

- [ ] **Step 1: Write the failing tests**

`tests/test_portal_roster.py`:

```python
from __future__ import annotations

from wtr.portal.roster import CONTOSO, PortalUser, parse_user_rows

HEADERS = ["Username", "Name", "Organization", "Email", "Admin", "Project Admin",
           "Active", "External", "Forced Project", "Default Query",
           "Notifications", "Last Login", "Created By", "Actions"]
ROWS = [
    ["a.brooks", "Cameron Brooks", "Woodgrove Bank", "user@woodgrove.example", "", "", "Active",
     "", "Business Modeling", "Open Tickets", "", "01/06/2026", "hjacobs", ""],
    ["a.kendall", "Dawson Kendall", "Contoso", "-", "", "", "Active", "", "-",
     "open tickets", "", "07/29/2026", "vera", ""],
    ["A.Patel", "Duarte Patel", "Contoso", "user@contoso.example", "", "", "Active",
     "", "-", "Tickets Due Response", "", "07/29/2026", "vance", ""],
    ["admin", "System", "Contoso", "-", "", "", "Inactive", "", "-", "-", "",
     "-", "-", ""],
]


def test_only_contoso_users_are_retained():
    """The list holds 298 people across 30 organisations — other companies'
    staff must never be retained."""
    users, _ = parse_user_rows(ROWS, HEADERS)
    assert {u.username for u in users} == {"a.kendall", "A.Patel", "admin"}
    assert all(u.organization == CONTOSO for u in users)


def test_a_non_contoso_row_is_dropped_silently_not_flagged():
    """Other orgs are not anomalies — they are simply not ours."""
    _, devs = parse_user_rows(ROWS, HEADERS)
    assert devs == []


def test_display_name_is_captured_for_the_ds_attendance_mapping():
    """The Name column supplies the full-name mapping the old attendance
    workbook keyed on: moretti = Moretti Zion."""
    users, _ = parse_user_rows(ROWS, HEADERS)
    patel = next(u for u in users if u.username == "A.Patel")
    assert patel.display_name == "Duarte Patel"


def test_active_is_parsed_as_a_bool():
    users, _ = parse_user_rows(ROWS, HEADERS)
    by_name = {u.username: u for u in users}
    assert by_name["a.kendall"].active is True
    assert by_name["admin"].active is False


def test_a_blank_username_is_flagged():
    bad = ROWS + [["", "Nobody", "Contoso", "-", "", "", "Active", "", "-", "-",
                   "", "-", "-", ""]]
    users, devs = parse_user_rows(bad, HEADERS)
    assert [d.kind for d in devs] == ["missing_username"]
    assert len(users) == 3


def test_portal_user_is_frozen():
    import dataclasses
    import pytest
    u = PortalUser("x", "X", CONTOSO, True)
    with pytest.raises(dataclasses.FrozenInstanceError):
        u.username = "y"  # type: ignore[misc]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_portal_roster.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.portal.roster'`

- [ ] **Step 3: Write the implementation**

`wtr/portal/roster.py`:

```python
"""Read the Contoso user list from /admin/users.

Observed: 14 columns, 298 active users across 30 organisations, 78 of them
Contoso. There is NO Organization filter on the table, so filtering happens
client-side here.

SAFETY: the row actions are "Edit User" and "Delete User". This module clicks
NEITHER — it reads the list only. Every retained row is checked for
Organization == "Contoso" first, because the list holds other companies' staff.

Department is NOT on this page; it lives behind the per-user Edit form. The
roster store carries it instead, seeded offline and editable.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from wtr.core.model import Deviation
from wtr.portal.browser import PortalBrowser
from wtr.portal.paging import USERS_PAGER, cell, header_index

USERS_PATH = "/admin/users"
CONTOSO = "Contoso"


@dataclass(frozen=True)
class PortalUser:
    """One row of the user list. Department is deliberately absent — see module docstring."""

    username: str
    display_name: str
    organization: str
    active: bool


def parse_user_rows(rows: Sequence[Sequence[str]], headers: Sequence[str]
                    ) -> tuple[list[PortalUser], list[Deviation]]:
    """Return the Contoso users only. Other organisations are dropped silently."""
    index = header_index(headers)
    users: list[PortalUser] = []
    deviations: list[Deviation] = []
    for row in rows:
        organization = cell(row, index, "Organization")
        if organization != CONTOSO:
            continue                    # another company's staff: not ours
        username = cell(row, index, "Username")
        if not username:
            deviations.append(Deviation(
                "missing_username", "user row",
                "a Contoso row had a blank Username; skipped"))
            continue
        users.append(PortalUser(
            username=username,
            display_name=cell(row, index, "Name"),
            organization=organization,
            active=cell(row, index, "Active").lower().startswith("active")))
    return users, deviations


def fetch_users(browser: PortalBrowser) -> tuple[list[PortalUser], list[Deviation]]:
    """Page the whole user list and return the Contoso rows."""
    from wtr.portal.table import read_all_rows

    page = browser.new_page()
    try:
        page.goto(f"{browser.base}{USERS_PATH}", wait_until="domcontentloaded")
        headers, rows = read_all_rows(page, key_header="Username", pager=USERS_PAGER)
    finally:
        page.close()
    return parse_user_rows(rows, headers)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/`
Expected: `188 passed`

- [ ] **Step 5: Commit**

```bash
git add wtr/portal/roster.py tests/test_portal_roster.py
git commit -m "feat(portal): read the Contoso user list, list-only

Filters to Organization == Contoso client-side because the table has no
Organization filter and holds 298 people across 30 organisations. Clicks
neither Edit User nor Delete User. Department is not on this page."
```

---

## Task 10: Roster and settings store

**Files:**
- Create: `wtr/store/config.py`, `wtr/store/roster.py`
- Test: `tests/test_store_config.py`, `tests/test_store_roster.py`

**Interfaces:**
- Consumes: `wtr.core.model.RosterEntry`, `wtr.portal.roster.PortalUser`.
- Produces:
  - `wtr.store.config.config_path() -> Path` → `~/.contoso/wtr_settings.json`
  - `wtr.store.config.load(path: Path | None = None) -> dict`, `save(cfg: dict, path: Path | None = None) -> Path`
  - `wtr.store.roster.roster_path() -> Path` → `~/.contoso/wtr_roster.json`
  - `wtr.store.roster.load_roster(path: Path | None = None) -> list[RosterEntry]`
  - `wtr.store.roster.save_roster(entries: Sequence[RosterEntry], path: Path | None = None) -> Path`
  - `wtr.store.roster.merge_portal_users(existing: Sequence[RosterEntry], users: Sequence[PortalUser]) -> tuple[list[RosterEntry], list[Deviation]]`

**Seeded state from Phase 1's recon**, which `SEED_DEPARTMENTS` carries: 56 username→department mappings across Business Services, CSQA, Deployment, Development, Management and SQA. `Management` (`gilmore`, `wynn`) plus `Alambert`, `mtalbot`, `perry` and `finley` are seeded **excluded** — every published sheet omits them, and department alone does not predict exclusion (`shaymilan` is a team lead and *is* included). `Duarte.Patel` is seeded as an **alias** of `A.Patel`.

**No secret ever goes in these files.** The password lives in the keyring; `config.py` strips any key that looks like one.

- [ ] **Step 1: Write the failing tests**

`tests/test_store_config.py`:

```python
from __future__ import annotations

from wtr.store.config import DEFAULTS, load, save


def test_defaults_carry_the_portal_and_locations():
    assert DEFAULTS["portal_url"] == "https://portal.contoso.example"
    assert DEFAULTS["holiday_locations"] == ["Offshore", "Karachi"]
    assert DEFAULTS["regular_days_baseline"] == 4.86
    assert DEFAULTS["standard_hours"] == 7.0


def test_load_returns_defaults_when_the_file_is_absent(tmp_path):
    cfg = load(tmp_path / "nope.json")
    assert cfg["portal_url"] == DEFAULTS["portal_url"]


def test_round_trip_preserves_overrides(tmp_path):
    path = tmp_path / "wtr_settings.json"
    save({"username": "AbdulK", "standard_hours": 8.0}, path)
    cfg = load(path)
    assert cfg["username"] == "AbdulK"
    assert cfg["standard_hours"] == 8.0
    assert cfg["portal_url"] == DEFAULTS["portal_url"]   # default still filled in


def test_a_secret_key_is_never_written(tmp_path):
    """Passwords belong in the keyring. If one is passed in, it must not land
    on disk."""
    path = tmp_path / "wtr_settings.json"
    save({"username": "AbdulK", "password": "s3cret", "token": "abc"}, path)
    text = path.read_text(encoding="utf-8")
    assert "s3cret" not in text
    assert "abc" not in text
    assert "password" not in text


def test_a_corrupt_file_falls_back_to_defaults_rather_than_raising(tmp_path):
    path = tmp_path / "wtr_settings.json"
    path.write_text("{not json", encoding="utf-8")
    assert load(path)["portal_url"] == DEFAULTS["portal_url"]
```

`tests/test_store_roster.py`:

```python
from __future__ import annotations

from wtr.core.model import RosterEntry
from wtr.portal.roster import CONTOSO, PortalUser
from wtr.store.roster import (
    SEED_DEPARTMENTS, SEED_EXCLUDED, load_roster, merge_portal_users, save_roster,
)


def test_the_seed_carries_the_departments_recon_derived():
    assert SEED_DEPARTMENTS["moretti"] == "Development"
    assert SEED_DEPARTMENTS["shaymilan"] == "Business Services"
    assert SEED_DEPARTMENTS["slena"] == "SQA"
    assert SEED_DEPARTMENTS["wynn"] == "Management"


def test_the_seed_excludes_the_people_every_published_sheet_omits():
    """Department alone does not predict exclusion — shaymilan is a team lead
    and IS included, while these four are not."""
    assert {"Alambert", "mtalbot", "perry", "finley"} <= SEED_EXCLUDED
    assert "shaymilan" not in SEED_EXCLUDED


def test_load_returns_the_seed_when_no_file_exists(tmp_path):
    entries = load_roster(tmp_path / "nope.json")
    by_name = {e.username: e for e in entries}
    assert by_name["moretti"].department == "Development"
    assert by_name["wynn"].included is False
    assert by_name["shaymilan"].included is True


def test_the_duarte_patel_rename_is_seeded_as_an_alias(tmp_path):
    """A.Patel is the same person as Duarte.Patel; without the alias their
    four-week history splits in two."""
    entries = load_roster(tmp_path / "nope.json")
    patel = next(e for e in entries if e.username == "A.Patel")
    assert "Duarte.Patel" in patel.aliases


def test_round_trip_preserves_aliases_and_the_include_flag(tmp_path):
    path = tmp_path / "wtr_roster.json"
    save_roster([RosterEntry("A.Patel", "Duarte Patel", "CSQA",
                             aliases=("Duarte.Patel",), included=True),
                 RosterEntry("wynn", "Wynn Riley", "Management",
                             included=False)], path)
    loaded = {e.username: e for e in load_roster(path)}
    assert loaded["A.Patel"].aliases == ("Duarte.Patel",)
    assert loaded["wynn"].included is False


def test_merge_adds_a_new_portal_user_with_no_department_and_flags_it():
    """A joiner must appear for a decision, never be silently included with a
    guessed department."""
    existing = [RosterEntry("moretti", "Moretti Zion", "Development")]
    users = [PortalUser("moretti", "Moretti Zion", CONTOSO, True),
             PortalUser("newbie", "New Person", CONTOSO, True)]
    merged, devs = merge_portal_users(existing, users)
    newbie = next(e for e in merged if e.username == "newbie")
    assert newbie.department == ""
    assert newbie.included is False
    assert any(d.kind == "roster_department_unknown" and "newbie" in d.subject
               for d in devs)


def test_merge_never_overwrites_a_department_you_have_already_set():
    existing = [RosterEntry("moretti", "Moretti Zion", "Development")]
    users = [PortalUser("moretti", "Moretti Z.", CONTOSO, True)]
    merged, _ = merge_portal_users(existing, users)
    assert merged[0].department == "Development"


def test_merge_flags_a_roster_member_the_portal_no_longer_lists():
    """m.peyton logged time but had no Contoso user record — a real case."""
    existing = [RosterEntry("m.peyton", "M Peyton", "Deployment")]
    merged, devs = merge_portal_users(existing, [])
    assert any(d.kind == "roster_not_in_portal" for d in devs)
    assert {e.username for e in merged} == {"m.peyton"}   # kept, not dropped
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_store_config.py tests/test_store_roster.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.store.config'`

- [ ] **Step 3: Write the implementation**

`wtr/store/config.py`:

```python
"""Non-secret settings at ~/.contoso/wtr_settings.json.

Follows the pattern the Incident Report Scraper established. No password ever
lands here — that lives in the Windows keyring.
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULTS: dict = {
    "portal_url": "https://portal.contoso.example",
    "username": None,
    "output_root": None,
    "headless": True,
    "regular_days_baseline": 4.86,
    "standard_hours": 7.0,
    "half_day_weight": 0.5,
    "red_threshold": 7.0,
    "holiday_locations": ["Offshore", "Karachi"],
}
_SECRET_HINTS = ("password", "pass", "secret", "token", "key")


def config_path() -> Path:
    return Path.home() / ".contoso" / "wtr_settings.json"


def _is_secret(name: str) -> bool:
    return any(hint in name.lower() for hint in _SECRET_HINTS)


def load(path: Path | None = None) -> dict:
    """Return settings, defaults filled in. A corrupt file falls back silently."""
    target = Path(path) if path else config_path()
    cfg = dict(DEFAULTS)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
        cfg.update({k: v for k, v in data.items() if not _is_secret(k)})
    except (OSError, json.JSONDecodeError):
        pass
    return cfg


def save(cfg: dict, path: Path | None = None) -> Path:
    """Write settings, dropping anything that looks like a secret."""
    target = Path(path) if path else config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    clean = {k: v for k, v in {**DEFAULTS, **cfg}.items() if not _is_secret(k)}
    target.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    return target
```

`wtr/store/roster.py`:

```python
"""The roster: username -> display name, department, aliases, include flag.

Seeded from Phase 1's recon (56 mappings derived offline from the Department
column of two sample exports) and editable thereafter. Department is NOT on the
portal's user list — it lives behind the per-user Edit form — so this file is
the source of truth until someone fills the gaps in.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from wtr.core.model import Deviation, RosterEntry
from wtr.portal.roster import PortalUser

SEED_DEPARTMENTS: dict[str, str] = {
    # Business Services
    "Alambert": "Business Services", "oakes": "Business Services",
    "mtalbot": "Business Services", "perry": "Business Services",
    "shaymilan": "Business Services", "uma.bailey": "Business Services",
    "upton": "Business Services", "vance": "Business Services",
    "xavier": "Business Services",
    # CSQA
    "A.Patel": "CSQA", "finley": "CSQA", "fparker": "CSQA", "hjacobs": "CSQA",
    "m.duarte": "CSQA", "quinlan": "CSQA", "zeller": "CSQA",
    # Deployment
    "dallas.brooks": "Deployment", "hayden": "Deployment", "m.chen01": "Deployment",
    "m.joss": "Deployment", "m.peyton": "Deployment",
    "skyler": "Deployment",
    # Development
    "a.kendall": "Development", "aellis": "Development", "alex": "Development",
    "brennan.morgan": "Development", "hollis.yvonne": "Development",
    "lindqvist": "Development", "moretti": "Development", "m.uma": "Development",
    "ollie.selma": "Development", "pryce": "Development",
    "rafael.tanaka": "Development", "Rory": "Development",
    "Sterling.Ferris": "Development", "upton.sandoval": "Development",
    "whitaker.brooks": "Development", "Wynn.Bailey": "Development", "yardley": "Development",
    # Management
    "gilmore": "Management", "wynn": "Management",
    # SQA
    "Brooks.Winslow": "SQA", "calloway.dallas": "SQA", "emerson.bailey": "SQA",
    "Greer": "SQA", "osborne": "SQA", "petrov.brooks": "SQA", "sam": "SQA",
    "s.lachance": "SQA", "taylork": "SQA", "slena": "SQA", "tremont": "SQA",
    "uhartley": "SQA", "wade.jamie": "SQA", "wexlertanaka": "SQA",
    "xavier.hugo": "SQA",
}

# Every published sheet omits these. Department alone does not predict it —
# shaymilan is a team lead and IS included.
SEED_EXCLUDED: set[str] = {
    "gilmore", "wynn",                       # Management
    "Alambert", "mtalbot", "perry",          # Business Services, never reported
    "finley",                                # CSQA, never reported
}

# A.Patel is the same person as Duarte.Patel. Without this, their four-week
# history splits in two across the rename.
SEED_ALIASES: dict[str, tuple[str, ...]] = {"A.Patel": ("Duarte.Patel",)}


def roster_path() -> Path:
    return Path.home() / ".contoso" / "wtr_roster.json"


def seed_roster() -> list[RosterEntry]:
    """The Phase 1 roster, used when no file exists yet."""
    return [
        RosterEntry(
            username=name,
            display_name=name,
            department=department,
            aliases=SEED_ALIASES.get(name, ()),
            included=name not in SEED_EXCLUDED,
        )
        for name, department in sorted(SEED_DEPARTMENTS.items(),
                                       key=lambda kv: kv[0].lower())
    ]


def load_roster(path: Path | None = None) -> list[RosterEntry]:
    """Load the roster, falling back to the seed when absent or corrupt."""
    target = Path(path) if path else roster_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return seed_roster()
    return [
        RosterEntry(
            username=e["username"],
            display_name=e.get("display_name", e["username"]),
            department=e.get("department", ""),
            aliases=tuple(e.get("aliases", ())),
            included=bool(e.get("included", True)),
        )
        for e in data.get("members", [])
    ]


def save_roster(entries: Sequence[RosterEntry], path: Path | None = None) -> Path:
    target = Path(path) if path else roster_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"members": [
        {"username": e.username, "display_name": e.display_name,
         "department": e.department, "aliases": list(e.aliases),
         "included": e.included}
        for e in entries
    ]}
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                      encoding="utf-8")
    return target


def merge_portal_users(existing: Sequence[RosterEntry],
                       users: Sequence[PortalUser]
                       ) -> tuple[list[RosterEntry], list[Deviation]]:
    """Reconcile the stored roster against the portal's Contoso user list.

    A joiner is added with NO department and included=False, plus a deviation —
    guessing a department would put someone in the wrong team's average, and
    silently including them would change a published number without anyone
    deciding to. A stored member the portal no longer lists is KEPT (their
    historical hours still count) and flagged.
    """
    by_name = {e.username: e for e in existing}
    deviations: list[Deviation] = []
    merged = list(existing)

    for user in users:
        if user.username in by_name:
            continue
        merged.append(RosterEntry(
            username=user.username, display_name=user.display_name,
            department="", aliases=(), included=False))
        deviations.append(Deviation(
            "roster_department_unknown", user.username,
            f"{user.display_name!r} is on the portal but not the roster; "
            f"department unknown, excluded until you set one"))

    portal_names = {u.username for u in users}
    if users:
        for entry in existing:
            if entry.username not in portal_names:
                deviations.append(Deviation(
                    "roster_not_in_portal", entry.username,
                    "on the roster but not in the portal's Contoso user list; "
                    "kept, since historical hours still count"))

    merged.sort(key=lambda e: e.username.lower())
    return merged, deviations
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/`
Expected: `201 passed`

- [ ] **Step 5: Commit**

```bash
git add wtr/store/config.py wtr/store/roster.py tests/test_store_config.py tests/test_store_roster.py
git commit -m "feat(store): roster and settings persistence

Roster is seeded with the 56 department mappings derived during Phase 1 recon,
the four people every published sheet omits, and the Duarte.Patel -> A.Patel
alias. A joiner is added with no department and excluded, plus a deviation:
guessing would put someone in the wrong team's average. No secret is ever
written — the password stays in the keyring."
```

---

## Task 11: The CLI

**Files:**
- Create: `wtr/cli.py`, `wtr/__main__.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `wtr.cli.parse_args(argv: Sequence[str]) -> argparse.Namespace`
  - `wtr.cli.resolve_monday(week: str | None, today: date) -> date`
  - `wtr.cli.output_path(root: Path, window: Sequence[date]) -> Path`
  - `wtr.cli.run(argv: Sequence[str], *, fetcher=None, today: date | None = None) -> int`
  - `wtr.cli.main() -> int`

`fetcher` is a seam: `run` calls `fetcher(browser_settings, monday)` and expects `(ledger_rows, prior_rows, leaves, calendar_entries, portal_users, deviations, raw_records)`. Tests pass a fake, so **no test opens a browser**.

**Output path** mirrors the existing tree: `<root>/January 2026/January 26 - 31/Contoso Time Ledger 01-26 to 01-31.xlsx`.

- [ ] **Step 1: Write the failing tests**

`tests/test_cli.py`:

```python
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from wtr.cli import output_path, parse_args, resolve_monday, run


def test_resolve_monday_defaults_to_the_last_complete_week():
    """Run on Wed 4 Feb 2026 -> the last complete Mon-Sat week began Mon 26 Jan."""
    assert resolve_monday(None, date(2026, 2, 4)) == date(2026, 1, 26)


def test_resolve_monday_snaps_an_explicit_date_back_to_its_monday():
    assert resolve_monday("2026-01-29", date(2026, 2, 4)) == date(2026, 1, 26)


def test_resolve_monday_rejects_junk():
    with pytest.raises(SystemExit):
        resolve_monday("last-tuesday", date(2026, 2, 4))


def test_output_path_mirrors_the_existing_folder_tree(tmp_path):
    window = [date(2026, 1, d) for d in range(26, 32)]
    got = output_path(tmp_path, window)
    assert got.parent.parent.name == "January 2026"
    assert got.parent.name == "January 26 - 31"
    assert got.name == "Contoso Time Ledger 01-26 to 01-31.xlsx"


def test_parse_args_accepts_a_week_and_an_output_root():
    args = parse_args(["--week", "2026-01-26", "--output", "C:/out"])
    assert args.week == "2026-01-26"
    assert args.output == "C:/out"


def test_run_writes_a_workbook_without_touching_a_browser(tmp_path):
    """The fetcher seam means the whole pipeline is testable offline."""
    from wtr.core.model import CalendarEntry, LeaveRecord, LedgerRow, RosterEntry
    from wtr.portal.roster import CONTOSO, PortalUser

    monday = date(2026, 1, 26)

    def fake_fetcher(settings, mon):
        assert mon == monday
        rows = [LedgerRow("moretti", monday, 7.5),
                LedgerRow("slena", monday, 7.0)]
        return (
            rows, rows,
            [LeaveRecord("slena", "Half Day", monday, monday)],
            [CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "Offshore")],
            [PortalUser("moretti", "Moretti Zion", CONTOSO, True),
             PortalUser("slena", "Tessa Lena", CONTOSO, True)],
            [], [{"UserName": "moretti", "DURATION": "7.5"}],
        )

    code = run(["--week", "2026-01-26", "--output", str(tmp_path)],
               fetcher=fake_fetcher, today=date(2026, 2, 4))
    assert code == 0
    written = list(tmp_path.rglob("*.xlsx"))
    assert len(written) == 1
    assert written[0].name == "Contoso Time Ledger 01-26 to 01-31.xlsx"


def test_run_reports_a_nonzero_code_when_the_fetch_fails(tmp_path):
    def boom(settings, mon):
        raise RuntimeError("portal unreachable")

    code = run(["--week", "2026-01-26", "--output", str(tmp_path)],
               fetcher=boom, today=date(2026, 2, 4))
    assert code == 1
    assert list(tmp_path.rglob("*.xlsx")) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_cli.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'wtr.cli'`

- [ ] **Step 3: Write the implementation**

`wtr/cli.py`:

```python
"""Command line entry point: portal -> engine -> workbook.

    python -m wtr --week 2026-01-26 --output "C:/path/to/reports"

`run(..., fetcher=...)` takes a fetcher seam so the whole pipeline is testable
without opening a browser.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

from wtr.core.assemble import build_report
from wtr.core.calendar import monday_of, week_label, week_window
from wtr.core.model import Settings
from wtr.report.excel_writer import write_workbook
from wtr.store import config as config_store
from wtr.store import roster as roster_store

MONTHS = ("January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December")


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="wtr", description="Build the Contoso weekly time ledger report.")
    parser.add_argument("--week", default=None,
                        help="any date in the target week (YYYY-MM-DD); "
                             "defaults to the last complete week")
    parser.add_argument("--output", default=None,
                        help="output root; defaults to the configured output_root")
    parser.add_argument("--show-browser", action="store_true",
                        help="run Chrome visibly instead of headless")
    return parser.parse_args(list(argv))


def resolve_monday(week: str | None, today: date) -> date:
    """Return the Monday of the target week.

    With no --week, use the last COMPLETE week: this week's Monday minus seven
    days, so a Wednesday run reports the week that finished on Saturday rather
    than a partial current week.
    """
    if week is None:
        return monday_of(today) - timedelta(days=7)
    try:
        return monday_of(datetime.strptime(week, "%Y-%m-%d").date())
    except ValueError:
        raise SystemExit(f"--week must be YYYY-MM-DD, got {week!r}")


def output_path(root: Path, window: Sequence[date]) -> Path:
    """Mirror the existing tree: <root>/<Month YYYY>/<Month d - d>/<file>.xlsx"""
    start, end = window[0], window[-1]
    month_dir = f"{MONTHS[start.month - 1]} {start.year}"
    week_dir = f"{MONTHS[start.month - 1]} {start.day} - {end.day}"
    # week_label already returns "01-26 to 01-31" — exactly the filename form.
    name = f"Contoso Time Ledger {week_label(window)}.xlsx"
    return Path(root) / month_dir / week_dir / name


def _default_fetcher(settings: dict, monday: date):
    """Real portal fetch. Imported lazily so tests never need Playwright."""
    from wtr.portal.browser import PortalBrowser
    from wtr.portal.holidays import fetch_holidays
    from wtr.portal.ledger import fetch_ledger
    from wtr.portal.leaves import fetch_leaves
    from wtr.portal.login import login
    from wtr.portal.roster import fetch_users
    from wtr.store.creds import load_password

    username = settings.get("username")
    if not username:
        raise SystemExit(
            "No username configured. Set it in ~/.contoso/wtr_settings.json.")

    deviations = []
    with tempfile.TemporaryDirectory() as tmp:
        with PortalBrowser(settings["portal_url"],
                           headless=settings.get("headless", True)) as browser:
            login(browser, username, load_password(username))
            rows, ledger_devs, records = fetch_ledger(browser, monday, Path(tmp))
            leaves, leave_devs = fetch_leaves(browser)
            calendar_entries, cal_devs = fetch_holidays(browser)
            users, user_devs = fetch_users(browser)
    deviations.extend(ledger_devs + leave_devs + cal_devs + user_devs)
    # One pull covers the current week and all three history windows.
    return rows, rows, leaves, calendar_entries, users, deviations, records


def run(argv: Sequence[str], *, fetcher=None, today: date | None = None) -> int:
    args = parse_args(argv)
    today = today or date.today()
    monday = resolve_monday(args.week, today)
    window = week_window(monday)

    cfg = config_store.load()
    if args.show_browser:
        cfg["headless"] = False
    root = Path(args.output or cfg.get("output_root") or Path.cwd())

    fetch = fetcher or _default_fetcher
    try:
        (rows, prior_rows, leaves, calendar_entries, users,
         fetch_devs, records) = fetch(cfg, monday)
    except SystemExit:
        raise
    except Exception as exc:                      # noqa: BLE001 - report and exit
        print(f"Fetch failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    stored = roster_store.load_roster()
    roster, roster_devs = roster_store.merge_portal_users(stored, users)
    roster_store.save_roster(roster)

    settings = Settings(
        regular_days_baseline=cfg["regular_days_baseline"],
        standard_hours=cfg["standard_hours"],
        half_day_weight=cfg["half_day_weight"],
        red_threshold=cfg["red_threshold"],
        holiday_locations=frozenset(cfg["holiday_locations"]),
    )
    report = build_report(
        ledger_rows=rows, leaves=leaves, calendar_entries=calendar_entries,
        roster=roster, monday=monday, settings=settings,
        prior_ledger_rows=prior_rows)
    report.deviations.extend(list(fetch_devs) + roster_devs)

    target = output_path(root, window)
    written = write_workbook(report, target, raw_records=records)
    print(f"Wrote {written}")
    print(f"{len(report.members)} members, "
          f"{len(report.departments)} departments, "
          f"{len(report.deviations)} deviation(s)")
    for dev in report.deviations[:20]:
        print(f"  [{dev.kind}] {dev.subject}: {dev.detail}")
    if len(report.deviations) > 20:
        print(f"  ... and {len(report.deviations) - 20} more "
              f"(all of them are on the Validation sheet)")
    return 0


def main() -> int:
    return run(sys.argv[1:])
```

`wtr/__main__.py`:

```python
"""Entry point for `python -m wtr`."""
from __future__ import annotations

import sys

from wtr.cli import main

if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/`
Expected: `208 passed`

- [ ] **Step 5: Verify the CLI's help works without a browser**

Run: `python -m wtr --help`
Expected: usage text listing `--week`, `--output`, `--show-browser`. No Playwright import error — the portal modules are imported lazily inside `_default_fetcher`.

- [ ] **Step 6: Commit**

```bash
git add wtr/cli.py wtr/__main__.py tests/test_cli.py
git commit -m "feat(cli): one command from portal to workbook

python -m wtr --week 2026-01-26 --output <root>. A fetcher seam keeps the whole
pipeline testable without a browser, and the portal modules are imported lazily
so --help works without Playwright. Output mirrors the existing folder tree."
```

---

## Task 12: First real run against the portal

**Files:**
- Modify: `docs/PHASE2-HANDOFF.md` (record what the first real run found)
- Create: `docs/first-real-run-<date>.md`

**Interfaces:** none — this task produces evidence, not code.

**This is the task the whole phase exists for.** Everything before it was tested against fixtures. This runs the real thing and checks the output against a sheet the team already has.

- [ ] **Step 1: Confirm the live smoke tests pass**

Run: `python -m pytest -m live -v`
Expected: login succeeds and the YTD export returns more than 1,000 records.

**If either fails, stop and report** — do not proceed to a full run against a portal you cannot reliably reach.

- [ ] **Step 2: Run the CLI for a week that has a published sheet**

Run:

```bash
python -m wtr --week 2026-01-26 --show-browser \
  --output "C:/Users/USER/AppData/Local/Temp/wtr-firstrun"
```

**`--show-browser` is required for this run**, at the user's explicit request: a visible Chrome window so they can watch what is clicked. The first run against `/admin/users` — whose row actions are `Edit User` and `Delete User` — is the one worth watching directly rather than trusting from code review alone.

Write the output to the temp path above, **never into `Sample Output/`** — the published sheets are the reference we reconcile against and must not be overwritten.

Chosen because `Sample Output/January 2026/January 25 - 31/Jan 25 - 31.xlsx` is the week with the richest recon evidence: 48 of 50 per-user totals already reconcile, and it contains the `"HALF DAYS"` hand-overrides, `slena`'s full-week leave, and the `Duarte.Patel`/`A.Patel` rename.

Record the run's stdout verbatim, including every deviation.

- [ ] **Step 3: Compare the generated workbook against the published sheet**

Open both and compare, per member: `H` Grand Total, `I` Regular Days, `J` Absent days, `K` Days Reported, `M` Average — plus each department's `M`, `N` and `T`.

Write the comparison into `docs/first-real-run-<date>.md` as a table, classifying every difference as one of:

- **expected-fix** — the engine is right and the sheet was wrong (a hand-typed `J` override, a stale divisor, the off-by-one `SUM`, the negative `Days Reported`)
- **roster** — a person included or excluded differently
- **UNEXPLAINED**

**An UNEXPLAINED difference is the finding this task exists to produce.** Report it prominently; do not rationalise it.

- [ ] **Step 4: Check the things only a real run can show**

- Does the Validation sheet list the holidays actually applied, and is `Regular Days` 4.86 for this week (no Offshore/Karachi holiday falls in 26–31 Jan)?
- Are any calendar entries reported as ignored? The junk `jhkhjkhjk4` row is Onshore, so it should appear as ignored rather than silently dropped.
- Do the `"HALF DAYS"` people get the right `J` now that real leave records are present? `moretti`'s hand-typed `1.5` is the calibration case — three half days.
- Does `slena` show `K = 0` and `M = N/A`, with the workbook's `K` formula containing `MAX`?
- How long did the run take, and how large is the workbook?

- [ ] **Step 5: Record the findings and commit**

Append a "First real run" section to `docs/PHASE2-HANDOFF.md` covering what reconciled, what did not, and anything that needs a Phase 3 decision.

```bash
git add docs/PHASE2-HANDOFF.md docs/first-real-run-*.md
git commit -m "docs: record the first real end-to-end run against the portal"
```

---

## Self-Review

**1. Spec coverage (§4 Data acquisition):**

| Spec requirement | Task |
|---|---|
| Login once, shared context | 3 |
| Report 84 YTD via View Data → Export CSV | 5 |
| Last Year report when the window crosses Jan 1 | 5 (`needs_last_year`) |
| Leaves from `/timeledger/user-holidays` | 6 |
| Holidays from `/timeledger/holidays` | 8 |
| Roster from `/admin/users`, Contoso only | 9 |
| Department from the Edit route | **deliberately not in this phase** — see below |
| Drive the UI, never the API | Global Constraints + 5 |
| Retry with backoff | 5 |
| No synthetic DOM events | 7 |
| Paginate by waiting for change | 7 |
| Locate Edit-form fields structurally | not applicable — no Edit form is opened |
| Roster/settings persistence | 10 |
| Runnable end to end | 11, 12 |

**Deliberate scope decision, stated rather than hidden:** reading `Department` from the per-user Edit route (`/admin/users/{id}/edit`) is **not** in this plan. Eight of the 62 time-logging Contoso users still lack a department. The roster seed covers the other 54, and `merge_portal_users` flags each unknown rather than guessing. Opening 8 live edit forms is the highest-risk portal interaction in the project and deserves its own reviewed task with the user watching — it is listed as the first candidate for Phase 2b.

**2. Placeholder scan:** no TBDs. Every code step contains runnable code; every test step contains real assertions.

**3. Type consistency — checked across tasks:**

- `build_report` moves to `wtr.core.assemble` in Task 1; Tasks 2 and 11 both import it from there.
- `PortalBrowser.base` (Task 3) is used by Tasks 5, 6, 8, 9 to build URLs.
- `read_all_rows(page, *, key_header, pager, rows_per_page, max_pages, adapter)` (Task 7) is called by 6, 8 and 9 with `key_header` values `"ID"`, `"Id"` and `"Username"` — **note the case difference between the leaves table's `ID` and the holidays table's `Id`**, which is exactly why cells are read by name.
- `PagerSelectors.selector()` (Task 4) is used by Task 7's `_PlaywrightAdapter`.
- `parse_portal_date` is defined in Task 6 and imported by Task 8 — deliberate, to keep one `M/D/YYYY` parser.
- `PortalUser(username, display_name, organization, active)` (Task 9) is consumed by `merge_portal_users` (Task 10) and the CLI's fake fetcher (Task 11).
- `Deviation(kind, subject, detail)` — the existing Phase 1 signature — is used by every adapter.
- Task 6 imports `wtr.portal.table` before Task 7 creates it; Step 4 of Task 6 names this and gives the fallback (local import). Tasks 8 and 9 import it locally inside their fetch functions, avoiding the issue entirely.

**Four issues found and fixed inline** (all in this plan, found by verifying the Phase 1 interfaces the plan's code assumes rather than trusting them):

1. Task 6 imported `wtr.portal.table` before Task 7 created it → **Execution Order** section added: 1, 2, 3, 4, 7, 6, 8–12.
2. Task 2's `rendered_member_values` referenced a `DEPT_LABELS` constant **that does not exist** in `scripts/replay_samples.py`. Replaced with the existing structural `_formula_rows()` helper that `read_general_report` already uses, plus a step to verify it classifies our own writer's output.
3. Task 2 hardcoded the string `"N/A"`; `excel_writer` exports it as `NA`. Now imported.
4. Task 11's `output_path` built the filename with a `.replace(' to ', ' to ')` that does nothing — `week_label` already returns `01-26 to 01-31`. Now plain.

Verified against the real Phase 1 code, not assumed: `Settings` (all five fields), `LedgerRow(user, day, duration)`, `LeaveRecord(user, leave_type, from_date, to_date)`, `CalendarEntry(name, entry_type, day, location)`, `RosterEntry(username, display_name, department, aliases, included)`, `Deviation(kind, subject, detail)`, `rows_from_dicts -> tuple[list[LedgerRow], list[Deviation]]`, `week_label`, `week_window` (raises on a non-Monday), `prior_windows(monday, count=3)`, `monday_of`, and `WeeklyReport.deviations` being a mutable list.

---

## Execution Handoff

**Plan complete and saved to `docs/superpowers/plans/2026-08-04-wtr-v002-phase2-portal.md`. Two execution options:**

**1. Subagent-Driven (recommended)** — I dispatch a fresh subagent per task, review between tasks, fast iteration

**2. Inline Execution** — Execute tasks in this session using executing-plans, batch execution with checkpoints

**Which approach?**
