# Weekly Time Ledger v0.0.2 — deviation accuracy, outputs, branding, and weekly email

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the deviation log trustworthy, add a billable/non-billable split, ship the report as PDF as well as Excel, make the results readable and filterable by department, fix the branding, and email the report weekly from Outlook on a schedule.

**Architecture:** Unchanged. Calculation stays in pure `wtr/core/**`; new outputs go in `wtr/report/**`; GUI logic stays in Qt-free `wtr/gui/state.py` with widgets as thin views; the new email and scheduler layer goes in `wtr/notify/**` and is injected, never called directly from Qt.

**Tech Stack:** Python 3.12, PySide6, openpyxl, ReportLab **or** Qt's own `QPdfWriter` (Task 5 decides), `win32com` for Outlook, `schtasks` for Windows Task Scheduler.

**Baseline:** `main` at `e5db4c8`, **363 passed, 2 deselected**, version `0.0.1`.

---

## Decisions taken with the user — do not revisit

| Decision | Answer |
|---|---|
| "The report" alongside the workbook | **PDF of the weekly grid** |
| Email account | **M365 / Outlook work account**, via **Outlook COM** — see below |
| Billable source column | **`BILLABLE` (YES/NO)** |
| Scheduling | **Windows Task Scheduler, fully unattended** |
| Department view | **Both** a dropdown filter **and** a Departments tab |
| Billable split location | **GUI, workbook and PDF** |

**Why Outlook COM rather than SMTP.** Verified on this machine: Outlook desktop 16.0 is installed with the default account already `user@contoso.example`, and `win32com` is available. `smtp.office365.com` advertises only `LOGIN XOAUTH2`; M365 tenants normally disable basic `LOGIN`, and `XOAUTH2` needs an app registration with IT approval. Outlook COM sends **through the user's already-authenticated profile** — no stored password, no app registration, no IT involvement.

**The constraint that comes with it, stated up front:** driving Outlook requires an interactive session. The scheduled task must be created with *"run only when the user is logged on"*. A task configured to run while logged out **cannot** send. Task 11 must set this explicitly and say so in the UI, not discover it in production.

---

## Global Constraints

- Python **3.12**. `from __future__ import annotations` everywhere. Type hints on public functions.
- `wtr/core/**` stays pure — stdlib only, no I/O, no Qt, no `win32com`. Enforced by `tests/test_core_purity.py`.
- **Never run `pip install` without asking.** Already present: PySide6 6.11.1, PyInstaller 6.6.0, Pillow 12.2.0, playwright 1.49.0, keyring 25.7.0, openpyxl 3.1.5, pywin32. **ReportLab is NOT installed** — Task 5 must either use Qt's built-in `QPdfWriter` or ask before adding a dependency.
- Run `python -m pytest tests/` — **never add `-q`** (`pytest.ini` sets it; doubling hides the count). Clear `__pycache__` after any mutation check.
- Baseline **363 passed, 2 deselected**. Nothing deleted, weakened or skipped. The 2 deselected are **live production-portal tests** — never run them, never un-deselect them.
- **No test may open a real window, hit the network, contact the portal, send an email, or create a scheduled task.** Qt tests run offscreen; Outlook and `schtasks` are injected behind seams and stubbed.
- **No test may read or write the real `~/.contoso/`** — it holds a working `username` and a curated 78-member roster. Use `tmp_path` / monkeypatched `Path.home()`.
- **No secret in any log, file, exception or fixture.** Recipient email addresses are ordinary config, not secrets, but the progress log still carries step names only.
- `pytest.approx` for floats. Conventional-commit prefixes.

---

## File Structure

| File | Responsibility |
|---|---|
| `wtr/core/model.py` | **modified** — `billable_hours` / `nonbillable_hours` on `MemberRow`, `DeptRow`, `WeeklyReport` |
| `wtr/core/normalize.py` | **modified** — carry `BILLABLE` through into `LedgerRow` |
| `wtr/core/metrics.py`, `assemble.py` | **modified** — sum the split per member and per department |
| `wtr/portal/ledger.py` | **modified** — scope deviations to the reported windows |
| `wtr/report/excel_writer.py` | **modified** — billable columns + summary cells |
| `wtr/report/pdf_writer.py` | **new** — branded A4 PDF of the grid |
| `wtr/gui/state.py` | **modified** — department filter, billable totals for the selection |
| `wtr/gui/preview.py` | **modified** — resizable tables, dept dropdown, billable boxes |
| `wtr/gui/departments.py` | **new** — Departments tab (one row per department) |
| `wtr/gui/palette.py` | **modified** — light header, real branding |
| `wtr/gui/splash.py` | **new** — branded startup splash |
| `wtr/gui/main_window.py` | **modified** — Save Excel / Save PDF / Email actions, resize handling |
| `wtr/notify/outlook.py` | **new** — send via Outlook COM behind a seam |
| `wtr/notify/schedule.py` | **new** — register/remove the weekly Task Scheduler job |
| `wtr/gui/email_panel.py` | **new** — sender/recipients/schedule settings |
| `wtr/__init__.py` | **modified** — `__version__ = "0.0.2"` |

---

## Task 1: Scope ledger deviations to the reported windows

**Files:** modify `wtr/portal/ledger.py`, `tests/test_portal_ledger.py`

**Interfaces:** `fetch_ledger(browser, monday, download_dir, today) -> (rows, deviations, records)` — signature unchanged; `deviations` becomes window-scoped.

**Why first.** On a real Jul 27 – Aug 1 report, **84 of 111 deviations were `bad_duration`, and only 6 fell inside the four weeks the report covers.** The other 78 were January–June problems from elsewhere in the 38,659-row YTD export. That is **93% of the deviation volume being noise**, which trains the user to ignore the panel that exists to protect them — and the panel is the last line of defence before a wrong report ships.

There were also 12 duplicated pairs (`quinlan 2026-07-10` reported four times, because four separate blank entries exist that day). Real data, but it must aggregate rather than repeat.

- [ ] **Step 1: Write the failing tests**

```python
def test_deviations_outside_the_reported_windows_are_dropped():
    """A July report must not surface January's data problems. 78 of 84
    bad_duration deviations on a real run came from outside the four windows."""
    from wtr.portal.ledger import scope_deviations_to_windows
    from wtr.core.model import Deviation

    monday = date(2026, 7, 27)
    keep = Deviation("bad_duration", "quinlan 2026-07-28", "unreadable DURATION ''")
    drop = Deviation("bad_duration", "quinlan 2026-01-07", "unreadable DURATION ''")
    kept = scope_deviations_to_windows([keep, drop], monday)
    assert [d.subject for d in kept] == ["quinlan 2026-07-28"]


def test_a_deviation_in_a_prior_history_window_is_kept():
    """The report covers four windows, not one. A problem three weeks back still
    changes an O/P/Q column and must be visible."""
    from wtr.portal.ledger import scope_deviations_to_windows
    from wtr.core.model import Deviation

    monday = date(2026, 7, 27)
    d = Deviation("bad_duration", "quinlan 2026-07-08", "unreadable DURATION ''")
    assert scope_deviations_to_windows([d], monday) == [d]


def test_a_deviation_with_no_parseable_date_is_always_kept():
    """Never drop something we cannot place. An unscopeable deviation is a
    reason to look, not a reason to hide it."""
    from wtr.portal.ledger import scope_deviations_to_windows
    from wtr.core.model import Deviation

    d = Deviation("empty_export", "report 84", "the export had no rows")
    assert scope_deviations_to_windows([d], date(2026, 7, 27)) == [d]


def test_identical_deviations_aggregate_with_a_count():
    """quinlan had four blank entries on 2026-07-10. That is one problem to look
    at, not four lines to scroll past."""
    from wtr.portal.ledger import aggregate_deviations
    from wtr.core.model import Deviation

    same = [Deviation("bad_duration", "quinlan 2026-07-10", "unreadable DURATION ''")] * 4
    out = aggregate_deviations(same)
    assert len(out) == 1
    assert "4" in out[0].detail          # the count must be visible
```

- [ ] **Step 2: Run to verify they fail** — `ImportError`.

- [ ] **Step 3: Implement.** Parse a trailing `YYYY-MM-DD` out of `Deviation.subject`; keep anything unparseable. Scope against `[week_window(monday), *prior_windows(monday, count=HISTORY_WINDOW_COUNT)]`. Aggregate by `(kind, subject, detail)` and append `" (×N)"` to the detail when `N > 1`.

- [ ] **Step 4: Verify.** Expected **367 passed, 2 deselected**.

- [ ] **Step 5: Prove it on real data.** Re-run `python -m wtr --output <temp>` and report the new deviation count and its breakdown by kind. Expect roughly **111 → ~25**. **Report the actual numbers**; if `bad_duration` does not drop to single digits, something is wrong with the date parsing rather than with the expectation.

- [ ] **Step 6: Commit** — `fix(portal): scope ledger deviations to the reported windows`

---

## Task 2: Billable / non-billable in the pure core

**Files:** modify `wtr/core/normalize.py`, `model.py`, `metrics.py`, `assemble.py`; `tests/test_normalize.py`, `tests/test_metrics_members.py`, `tests/test_metrics_report.py`

**Interfaces:**
- `LedgerRow(user, day, duration, billable: bool = False)` — **new field with a default**, so every existing construction keeps working (~40 call sites).
- `MemberRow.billable_hours: float`, `.nonbillable_hours: float`; same on `DeptRow`; `WeeklyReport.billable_total`, `.nonbillable_total`.

**The data, verified.** `BILLABLE` is `YES`/`NO` — 15,419 / 23,240 across the year. **`DONOT_BILL` is empty on all 38,659 rows** and must not be used. `CategoryBillable` exists and **disagrees with `BILLABLE` on 1,158 rows**, so `BILLABLE` is the per-entry truth and `CategoryBillable` looks like a category default — do not silently prefer it.

- [ ] **Step 1: Write the failing tests**

```python
def test_billable_yes_and_no_are_parsed_case_insensitively():
    rows, devs = rows_from_dicts([
        _rec(user="a", duration="4.0", billable="YES"),
        _rec(user="a", duration="3.0", billable="no"),
    ])
    assert [r.billable for r in rows] == [True, False]


def test_an_unrecognised_billable_value_defaults_to_non_billable_and_is_flagged():
    """Guessing billable=True would inflate a billing figure. Default to the
    conservative side and say so."""
    rows, devs = rows_from_dicts([_rec(user="a", duration="4.0", billable="")])
    assert rows[0].billable is False
    assert any(d.kind == "bad_billable" for d in devs)


def test_member_hours_split_by_billable_and_sum_to_the_grand_total():
    """The split must reconcile: any drift means hours vanished from one side."""
    report = _report_with(rows=[
        LedgerRow("a", JAN26, 4.0, billable=True),
        LedgerRow("a", JAN26, 3.0, billable=False),
    ])
    m = report.members[0]
    assert m.billable_hours == pytest.approx(4.0)
    assert m.nonbillable_hours == pytest.approx(3.0)
    assert m.billable_hours + m.nonbillable_hours == pytest.approx(m.grand_total)


def test_department_and_company_totals_also_reconcile():
    report = _report_with(...)
    for dept in report.departments:
        assert (dept.billable_hours + dept.nonbillable_hours
                == pytest.approx(dept.grand_total))
    assert (report.billable_total + report.nonbillable_total
            == pytest.approx(report.grand_total))


def test_the_split_covers_only_selected_members():
    """The user asked for the split over the people chosen for the report, not
    the whole company."""
    report = _report_with(..., selected={"a"})
    assert report.billable_total == pytest.approx(4.0)
```

- [ ] **Step 2–4:** implement, verify. **The reconciliation assertions are the point** — a split that does not sum to the existing Grand Total means hours were lost or double-counted, and the Grand Total is already trusted by the team.

- [ ] **Step 5: Confirm purity** — `python -m pytest tests/test_core_purity.py`.

- [ ] **Step 6: Commit** — `feat(core): split hours into billable and non-billable`

---

## Task 3: Billable in the workbook

**Files:** modify `wtr/report/excel_writer.py`, `wtr/report/validation_sheet.py`, `tests/test_excel_writer.py`

Two summary cells (billable / non-billable totals for the selection) plus per-member columns, per the user's choice of "GUI, workbook and PDF".

**Do not disturb the existing column layout the team reads.** Add the new columns **after** the current last column, and keep `H`–`T` exactly where they are. A test must assert the existing headers are still at their current letters.

- [ ] **Step 1: Write the failing tests** — including `test_existing_columns_have_not_moved`, which pins `H=Grand Total … T=Team Count` by letter.
- [ ] **Step 2–4:** implement, verify.
- [ ] **Step 5: Commit** — `feat(report): billable split in the workbook`

---

## Task 4: Branding — light header, real contrast, no white gap

**Files:** modify `wtr/gui/palette.py`, `wtr/gui/main_window.py`, `tests/test_gui_palette.py`, `tests/test_gui_widgets.py`

**The diagnosis, measured rather than guessed.** `assets/brand-logo.png` is genuinely transparent (81% of sampled pixels have `alpha=0`), so **no white box is baked into the file**. Its ink is **dark navy** — dominant `rgb(64,96,128)`, with `rgb(32,32,96)` and a warm `rgb(192,128,96)` accent. The current header paints `BRAND` `#51639e`, a **medium blue**. Dark navy on medium blue is the muddy, ugly result the user reported.

**The fix:** a **light header** so the dark-ink logo reads as designed, with the brand colour moved to an accent — a bottom rule on the header and the title in `BRAND_DEEP`. Also remove the `QLabel` white-fill inheritance that puts a box behind the pixmap, and drop the dead space beside the logo (the layout must not stretch the logo's label).

- [ ] **Step 1: Write the failing tests**

```python
def test_the_header_is_light_so_the_dark_ink_logo_reads():
    """The logo's ink is dark navy (#405f80 dominant). On the medium-blue brand
    colour it goes muddy, which is what the user saw."""
    css = stylesheet()
    header = _rule_for(css, "#header")
    assert BRAND not in header.get("background-color", ""), \
        "the header must not paint the brand colour behind a dark-ink logo"
    assert _is_light(header["background-color"])


def test_the_logo_label_has_no_background_fill():
    """A white rectangle behind a transparent PNG is the 'white background'
    complaint. The label must inherit nothing."""
    assert _rule_for(stylesheet(), "#logoLabel").get("background-color") in \
        (None, "transparent")


def test_the_brand_colour_still_appears_as_an_accent():
    """Removing the blue bar must not remove the branding."""
    assert BRAND in stylesheet()


def test_the_logo_label_does_not_stretch(qapp):
    """The dead space beside the logo was a stretching label, not a margin."""
    win = _window(...)
    assert win.logo.sizePolicy().horizontalPolicy() != QSizePolicy.Policy.Expanding
```

- [ ] **Step 2–4:** implement, verify. **Then look at it**: render the window offscreen, save a PNG of the header region, and actually view it. A contrast rule that passes a unit test can still look wrong; the complaint was visual, so the verification must be visual.
- [ ] **Step 5: Commit** — `fix(gui): light header so the dark-ink logo reads, brand as accent`

---

## Task 5: PDF of the weekly grid

**Files:** create `wtr/report/pdf_writer.py`, `tests/test_pdf_writer.py`

**Interfaces:** `write_pdf(report, path) -> Path`; raises `PdfLocked` on the same locked-file conditions `write_workbook` handles.

**Decide the engine first and say why.** **ReportLab is not installed.** Qt's `QPdfWriter`/`QPainter` is already available via PySide6 and needs no new dependency — but it lives in Qt, so `wtr/report/**` importing it would put Qt behind the CLI. **Options: (a) `QPdfWriter` and accept that PDF export requires PySide6, which the GUI already has and the CLI can import lazily; (b) ask the user to approve ReportLab.** Prefer (a); do not add a dependency without asking.

Content: branded header (logo + week label), the member grid with the same red flagging as the workbook, department rollups, the billable/non-billable split, and a deviation summary. A4, fits the existing `Sample Output/*.pdf` shape.

- [ ] **Step 1: Write the failing tests** — a real PDF is produced, is non-empty, starts with `%PDF`, contains the week label as extractable text, and **writes atomically** (reuse Task 1's `write_workbook` pattern: temp file in the same directory, `os.replace`, named error on a lock).
- [ ] **Step 2–5:** implement, verify, commit — `feat(report): branded A4 PDF of the weekly grid`

---

## Task 6: Resizable, readable result tables

**Files:** modify `wtr/gui/preview.py`, `wtr/gui/departments.py`, `tests/test_gui_widgets.py`

The user cannot read the results comfortably. Required:

- Columns **user-resizable** (`QHeaderView.Interactive`), with sensible initial widths — the member name column wide, numeric columns narrow.
- The grid **stretches with the window**, and the last column does not leave a dead gap.
- **Horizontal scrolling** rather than squashing when the window is narrow.
- Splitter between the grid and the deviation panel **remembers its position** within a session.
- **Window-resize edge cases**, which the user explicitly asked about: a very narrow window must not clip the toolbar into uselessness (set a sensible `minimumSize`), and a very short window must keep the grid usable rather than collapsing the deviation panel to zero.

- [ ] **Step 1: Write the failing tests**

```python
def test_columns_are_user_resizable(qapp):
    mode = pane.members.horizontalHeader().sectionResizeMode(0)
    assert mode == QHeaderView.ResizeMode.Interactive


def test_a_narrow_window_scrolls_rather_than_squashing(qapp):
    win.resize(640, 480)
    assert pane.members.horizontalScrollBarPolicy() != Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def test_the_window_has_a_minimum_size_so_the_toolbar_stays_usable(qapp):
    assert win.minimumWidth() >= 900 and win.minimumHeight() >= 600


def test_shrinking_to_the_minimum_keeps_both_panes_non_zero(qapp):
    """A collapsed deviation panel hides the warnings the panel exists for."""
    win.resize(win.minimumWidth(), win.minimumHeight())
    qapp.processEvents()
    assert all(size > 0 for size in win.preview_splitter.sizes())
```

- [ ] **Step 2–5:** implement, verify, commit — `feat(gui): resizable result tables and resize-safe layout`

---

## Task 7: Department filter and Departments tab

**Files:** create `wtr/gui/departments.py`; modify `wtr/gui/state.py`, `wtr/gui/preview.py`, `wtr/gui/main_window.py`; tests

**Interfaces:**
- `AppState.view_department: str | None` and `set_view_department(name)` — `None` means all.
- `AppState.visible_members(report)` — the report's members filtered by `view_department`.
- `DepartmentsPane(QWidget).show_report(report)` — one row per department: Grand Total, Team Count, per-head average, billable / non-billable.

**Keep filtering a view concern**, exactly as the selection tree does: filtering the *display* must never change `selected`, or the next run silently covers different people than the screen showed.

- [ ] **Step 1: Write the failing tests** — including `test_filtering_the_view_does_not_change_who_the_next_run_covers`, and that the Departments tab's per-head average matches the workbook's `N` for the same department.
- [ ] **Step 2–5:** implement, verify, commit — `feat(gui): department filter and a departmental summary tab`

---

## Task 8: Billable boxes in the GUI

**Files:** modify `wtr/gui/preview.py`, tests

Two prominent summary boxes above the grid — billable and non-billable hours **for the selected people**, with a percentage. They must **update when the department filter changes** so the numbers always match what is on screen, and a test must assert the two boxes sum to the visible Grand Total.

- [ ] Steps 1–5 as above. Commit — `feat(gui): billable / non-billable summary boxes`

---

## Task 9: Branded startup splash

**Files:** create `wtr/gui/splash.py`; modify `wtr/gui/__main__.py`, tests

`QSplashScreen` with the logo, product name, version from `wtr.__version__`, and a one-line status that updates while the roster loads. Dismisses when the window is ready, and **must not** appear during tests (constructed only from `__main__`).

**Never let the splash outlive a failed startup** — if `MainWindow.__init__` raises, the splash must be closed first, or the user is left with a frozen branded rectangle and no error.

- [ ] Steps 1–5. Commit — `feat(gui): branded startup splash`

---

## Task 10: Email the report via Outlook

**Files:** create `wtr/notify/__init__.py`, `wtr/notify/outlook.py`, `wtr/gui/email_panel.py`; modify `wtr/store/config.py`, `main_window.py`; tests

**Interfaces:**
- `wtr.notify.outlook.send_report(*, to, subject, body, attachments, sender=None, dispatcher=None) -> None`
- `dispatcher` is the **seam**: the default builds the Outlook COM object; tests inject a fake. **No test may construct a real Outlook object or send anything.**
- `wtr.notify.outlook.OutlookUnavailable(Exception)` — raised with an actionable message when Outlook is not installed or COM fails.
- Config gains `email_recipients: list[str]`, `email_subject_template: str`, `email_send_enabled: bool`. **Recipients are config, not secrets** — but `config.save()`'s secret-stripping must not accidentally drop a key containing "key"; verify `email_recipients` survives a round-trip.

**Send as the user, with no stored password**, through their authenticated Outlook profile (verified available, default account `user@contoso.example`).

- [ ] **Step 1: Write the failing tests**

```python
def test_send_report_attaches_both_outputs_and_addresses_every_recipient():
    sent = []
    send_report(to=["a@x.com", "b@x.com"], subject="S", body="B",
                attachments=[xlsx, pdf], dispatcher=_record_into(sent))
    assert sent[0]["To"] == "a@x.com; b@x.com"
    assert sorted(Path(p).suffix for p in sent[0]["attachments"]) == [".pdf", ".xlsx"]


def test_no_recipients_refuses_rather_than_sending_a_silent_nothing():
    with pytest.raises(ValueError, match="recipient"):
        send_report(to=[], subject="S", body="B", attachments=[], dispatcher=...)


def test_a_missing_attachment_refuses_before_sending():
    """Emailing a report that is not there is worse than not emailing."""
    with pytest.raises(FileNotFoundError):
        send_report(to=["a@x.com"], ..., attachments=[tmp_path / "nope.xlsx"], ...)


def test_outlook_unavailable_raises_an_actionable_error():
    with pytest.raises(OutlookUnavailable, match="Outlook"):
        send_report(..., dispatcher=_raises(OSError("CO_E_CLASSSTRING")))


def test_the_body_never_contains_a_credential():
    ...
```

- [ ] **Step 5: One real send, with the user's explicit go-ahead** — to the user's own address only, never to a colleague, and only after they confirm. Report what arrived.
- [ ] **Step 6: Commit** — `feat(notify): email the report through Outlook`

---

## Task 11: Weekly Windows Task Scheduler automation

**Files:** create `wtr/notify/schedule.py`; modify `wtr/gui/email_panel.py`, `wtr/cli.py`; tests

**Interfaces:**
- `register_weekly(*, day, time, runner=None) -> str` — creates the task via `schtasks`, returns its name.
- `unregister(name, runner=None) -> None`, `task_status(name, runner=None) -> str | None`
- `runner` is the **seam** — tests inject a fake; **no test may create, delete or query a real scheduled task.**
- `wtr/cli.py` gains `--headless-email` — pull, build, save both outputs, email, exit. No window.

**Two things this must get right, both stated to the user already:**
1. The task must be created **"run only when the user is logged on"** (`schtasks /RL LIMITED` with an interactive logon type). Outlook COM cannot run in a logged-out session, so a task configured otherwise fails silently every week.
2. The UI must **show the real task state** (`task_status`) rather than assuming registration worked, and must surface a failure to register instead of reporting success.

- [ ] **Step 1: Write the failing tests** — the `schtasks` argv contains the weekly schedule, the logged-on constraint, and a quoted executable path (**the project path contains spaces**, which is the classic silent break here); `unregister` is idempotent; a non-zero `schtasks` exit raises rather than reporting success.
- [ ] **Step 5: Register a real task with the user's go-ahead**, verify it appears in Task Scheduler, then remove it unless they want it kept.
- [ ] **Step 6: Commit** — `feat(notify): weekly scheduled run and email`

---

## Task 12: Version bump and tag

**Files:** modify `wtr/__init__.py`, `docs/PHASE2-HANDOFF.md`

- [ ] `__version__ = "0.0.2"`; a test asserts the splash and the PDF footer both read it from there rather than hard-coding it.
- [ ] Record in the handoff: the deviation-noise measurement (111 → actual), the `DONOT_BILL`-is-empty finding, the `CategoryBillable` 1,158-row disagreement, the Outlook-COM decision and its logged-on constraint.
- [ ] Tag `v0.0.2` after the merge.
- [ ] Commit — `chore: version 0.0.2`

---

## Self-Review

**Coverage of the user's requests:**

| Request | Task |
|---|---|
Identify/fix deviations | 1 (+ findings already reported)
Download report **and** Excel | 5, plus the Save actions in 6/10
Version the change | 12
Resizable result tables | 6
Window-resize edge cases | 6
Department-level filter | 7
Departments view | 7
Fix logo white space / contrast | 4
Branding + startup popup | 4, 9
Email weekly from my account | 10
Scheduler automation | 11
Billable vs non-billable boxes | 2, 3, 8

**Scope note, stated rather than hidden.** Tasks 10–11 (email + scheduler) are a genuinely separate subsystem from 1–9: they are outward-facing, touch OS integration, and carry the only "sends something to a person" risk in the project. They are planned last so 1–9 can ship as `0.0.2` on their own if the user prefers, with email following as `0.0.3`. **Recommend confirming that before starting Task 10.**

**Type consistency:** `LedgerRow` gains `billable` with a default so ~40 existing constructions are untouched; `MemberRow`/`DeptRow`/`WeeklyReport` gain fields consumed by Tasks 3, 5, 7, 8; `AppState.view_department` is consumed by 7 and 8; the `dispatcher`/`runner` seams in 10/11 mirror the `fetcher` seam that Phase 3 proved necessary.

**Placeholder scan:** Tasks 3, 7, 8, 9 compress their run/commit steps to "as above" but each carries its own test code and commit message. Task 5 has a genuine open decision (PDF engine) which is flagged for a ruling, not left blank.
