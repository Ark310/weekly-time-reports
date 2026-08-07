# Phase 1 → Phase 2 handoff

Phase 1 (the calculation engine) is merged to `main` at `8822013`. 144 tests green.
This file carries what the working ledger held and git does not: decisions, corrections,
and the open list. Read it before starting Phase 2.

---

## What Phase 1 delivers

- `wtr/core/` — pure calculation engine: `model`, `normalize`, `calendar`, `absence`, `metrics`.
  Stdlib-only and I/O-free, enforced by `tests/test_core_purity.py`, which resolves full
  dotted import paths (including relative imports) and rejects any `wtr.*` outside `wtr.core`.
- `wtr/report/` — `brand`, `validation_sheet`, `excel_writer`. Produces the `General Report`
  sheet with live auditable Excel formulas, a raw `export` sheet, and a `Validation` audit tab.
- `scripts/replay_samples.py` — replays the five historical sample workbooks offline and
  audits their department formulas.

It does **not** touch the portal. Leave, holiday and roster data must currently be supplied
by hand. That is Phase 2's job.

## Defects in the legacy spreadsheet, and their status

| # | Defect | Fixed | Verified against real sheets |
|---|---|---|---|
| 1 | `COUNTIF(A:G,"half day")` never matches `"HALF DAYS"` | yes — J derived from dated records | **yes** — literal `"HALF DAYS"` cell text read from the samples |
| 2 | Department divisors hardcoded (`/6`, `/17`, `/14`) | yes — `T=COUNT(...)`, `N=M/T` | **yes** — formula audit + rollup check |
| 3 | `SUM(M25:M40)` covers 16 of 17 member rows | yes — ranges derived from emitted rows | **yes** — found in 4 of 5 weeks |
| 4 | Leave markers overwrote logged hours | yes — number kept, marker to a cell note | partially (unit-tested) |
| 5 | `Days Reported` left at `−0.14` | yes — `max(...,0)` in the model **and** `=MAX(I-J,0)` in the sheet | **YES, as of 2026-08-04** — `m.joss` fully absent on real July data: `I=4.86`, `J=5.0`, emitted `K='=MAX(I21-J21,0)'` → `0.0`, `M='N/A'`. See `docs/first-real-run-2026-08-04.md`. The offline replay still cannot exercise it (it passes `leaves=[]`); real leave data was required. |

**Quantified harm found in your published sheets** (from `scripts/replay_samples.py`):

- Jan 25–31 SQA: `=M42/14` over 15 numeric members. The sheet's own data gives a per-head
  average of **7.7149**; the sheet published **8.2659**. ~7.1% overstated.
- Jan 4–10 CSQA: `=M10/5` over 6 members — ~20% overstated.
- Jan 4–10 SQA: `=M42/14` over 15 — ~7.1% overstated.
- Jan 25–31 Development: `M24=SUM(M25:M40)` sits beside `T24=COUNTIF(M25:M41,...)` — two
  formulas on the same row disagreeing about where the member block ends.

## Two defects found that were NOT on the original list

**Missing history read as `0.0`.** `_averages_for_window` reported a zero average for a prior
week with no data, which the occurrence counter then treated as a sub-threshold week. A member
averaging 7.72 h/day was flagged `R=3`; a new joiner `R=4` for weeks before employment. Now
`None` (renders `N/A`, excluded from R and S) when a person has neither hours nor leave in that
window. **Scoped to history only** — the current week deliberately keeps `0.0`-is-a-real-zero,
because a roster-active member who logged nothing that week is a real zero and belongs in the
department divisor. Leaking the `None` rule into the current week would drop real people out of
the divisor and inflate every department average. Two tests guard this, one at `member_row`
level and one through `build_report`.

**The renderer discarded the floor.** The model floored `Days Reported` at zero, then wrote
`K` as a live `=I-J` with `I` and `J` as values — so Excel recomputed `−0.14` anyway, and the
Grand Total `SUM`s absorbed it. Fixed to `=MAX(I-J,0)`. Every test and the replay had asserted
the *model* value; nothing asserted what the rendered formula evaluates to.

## Data-quality facts observed in real exports

- `DURATION` can contain the literal string `'null'` (seen for `tremont` and `uhartley`,
  Feb 2026). Counted as 0.0 **and** flagged as a `bad_duration` deviation.
- The portal's holiday table contains junk: an Onshore entry named `jhkhjkhjk4` on
  Thu 2025-12-11. The Offshore+Karachi location filter excludes it — but rejected entries are
  now surfaced as deviations rather than dropped silently.
- `Duarte.Patel` was renamed to `A.Patel` in the portal. Roster aliases handle this; without
  them a person's four-week history splits in two.
- Five usernames log time but are excluded from the report (`Alambert`, `mtalbot`, `perry`,
  `wynn`, `finley`). Department alone does not predict exclusion — `shaymilan` is a team lead
  and *is* included. A per-person include flag is required.

## Open items, carried forward with rulings

**Parked (real, non-blocking):**

- **Conditional-format priority collision.** `brand.py` pins `priority=1/2` on the R range,
  which now duplicates the auto-numbered priorities on the M and O:Q ranges. Non-functional
  today — those ranges never share a cell, so Excel never arbitrates — but it violates the
  OOXML unique-priority convention and could drift if a user reorders rules in Excel's Manage
  Rules dialog. Fix by computing max-existing-priority + 1/+2.
- **`_dates_in` is still unbounded.** `_touches_window` gates only the deviation appends; the
  per-day expansion loop is ungated. A `to_date = 2099` walks ~27,000 days, four times per
  report (~12 ms). Not a correctness bug. Iterate the six window dates instead.
- **History-`N/A` residual.** `not user_hours and not user_absences` cannot distinguish "no
  data for this week" from "employed, present, logged nothing". Both become `N/A` and drop out
  of R, so three idle prior weeks hide the pattern R exists to surface. Documented in the
  docstring and flagged on the Validation tab. **Fixing properly needs the pull's real coverage
  dates** — pass them as a keyword-only argument with a default, so no interface breaks.
- **Unknown-user deviation keying.** `hours_grid` aggregates unresolved names on raw case while
  resolution lowercases, so `Nolan` and `nolan` produce two deviations for one person. No hours
  lost.
- **Minor test gaps:** no test asserts the location filter on the `Working Day` path; no test
  for two Working Day entries deduping on one date; no test for `DeptRow(members=[])`.

**Recommended before Phase 2 builds on the engine:**

- **Split `wtr/core/metrics.py`.** It holds per-member math (`hours_grid`, `member_row`,
  `occurrence_and_average`, `sunday_hours`) and rollup orchestration (`_averages_for_window`,
  `build_report`) in one ~265-line module. The seam is clean now; it will not be once the GUI
  needs partial recomputes on selection changes.
- **Have the replay compare the rendered workbook, not the engine dataclasses.** That gap is
  exactly how the `=I-J` Critical slipped past eleven task reviews and the replay itself.
- **`write_workbook` is not atomic and has no handling for the file being open in Excel.**
  Near-certain on a OneDrive setup. Write to a sibling temp file and `os.replace`.
- **`build_report` has no progress hook.** A 36,000-row run will block the GUI thread in
  Phase 3.

## Corrections to reasoning recorded during Phase 1

Kept because each was wrong in a way that would recur:

1. **"Department defects cannot be verified offline" — wrong.** That argument holds for a
   *numeric* comparison (without leave data every member average is wrong, so `M_dept` is too).
   It does not hold for a *structural* one: defects 2 and 3 are formula-text defects, readable
   from the sample workbooks with `data_only=False` and no portal data at all. The audit now in
   `replay_samples.py` proves both, and found three previously unrecorded wrong averages.
2. **"`stopIfTrue` gives order-independent rule precedence" — wrong.** Excel resolves conflicts
   by priority *number*; `stopIfTrue` only suppresses lower-priority rules and cannot rescue one
   that lost the auto-numbering. Explicit priorities are required.
3. **"The replay verified the negative-days floor" — wrong.** Offline the harness passes
   `leaves=[]`, so nobody is ever fully absent and the floor is never exercised. The replay
   conclusively verifies defect 1 only.
4. **"Identify department rows by `N`/`T` formula presence" — incomplete.** The three earliest
   sample sheets predate the Team Count column, so their Grand Total row has neither and gets
   absorbed as a member. An `M=AVERAGE(...)` shape check is also needed.
5. **Tests were weaker than the properties they named, five times** — a purity guard that passed
   vacuously; a Sunday test that could not reach its branch; conditional-format ordering with no
   protection; an empty case with no test; and a purity guard that allowed `wtr.report` because
   it compared only the first dotted segment. All five originated in the plan's test code.
   **When a test protects something that matters, verify it bites** by reverting the fix and
   watching it fail.

## Where the design and recon live

- `docs/superpowers/specs/2026-07-29-weekly-time-ledger-design.md` — the agreed design.
- `docs/recon/2026-07-29-portal-recon.md` — every observed portal fact: report id 84
  (`Time Ledger Review (YTD)`) and its `Export CSV`, `/timeledger/user-holidays`,
  `/timeledger/holidays`, `/admin/users`, the encrypted-payload API that rules out direct
  calls, and the automation gotchas.
- `docs/superpowers/plans/2026-07-29-wtr-v001-phase1-engine.md` — the Phase 1 plan, kept in
  sync with the shipped code.

**One spec correction outstanding:** §6's formula table still shows `K` as `=I4-J4`, which
contradicted §5's `max(I − J, 0)` and caused the Critical. The code is now correct; the table
should be updated to `=MAX(I4-J4,0)`.

---

## Phase 3: the exe build — RESOLVED 2026-08-06

**The exe now builds and runs.** Defender exclusions were added (with the owner's
explicit approval, via an elevated prompt) for:

```
<project>uild
<project>\dist
```

`python -m PyInstaller wtr.spec --noconfirm` then completes: icon copied, manifest
embedded, PKG appended. Result is **113 MB**, and the Qt exclusions in the spec are
doing their job — a WebEngine-inclusive bundle would exceed 250 MB.

**Smoke test performed.** Note that PyInstaller onefile spawns a child: the parent
bootloader shows ~7 MB and *no* window title, so inspecting the parent alone looks
like a failure. The child renders `Contoso — Weekly Time Ledger` at ~140 MB working
set. Check `Get-Process` for the child before concluding a frozen build is broken.

The bundle was verified to contain the dependencies that fail *only* when frozen:
`keyring.backends.Windows`, `win32ctypes`, `playwright`, `openpyxl.writer`, and both
`assets/` files.

### Original diagnosis, kept because the failure mode will recur


`wtr.spec` is complete and correct — PyInstaller's **Analysis stage succeeds fully**,
resolving every hidden import that matters (`keyring.backends.Windows`,
`win32ctypes.core`, all of `playwright`, all of `openpyxl`), and it builds the PYZ
and PKG. Only the final `EXE` step fails:

```
win32ctypes.pywin32.pywintypes.error: (225, 'BeginUpdateResourceW',
  'Operation did not complete successfully because the file contains a virus
   or potentially unwanted software.')
```

Windows Defender blocks `BeginUpdateResource` on the freshly built binary — a
well-known false positive on PyInstaller's bootloader stub, not anything specific
to this project. Confirmed it is not a OneDrive interaction: the same failure
occurs building to `%LOCALAPPDATA%\Temp`. Confirmed it is not the icon: it also
fails with `icon=None`, because PyInstaller embeds a manifest through the same API.

The 270 KB exe left behind by a failed run is **the bootloader alone with no
payload appended** — it is not a working build and should be deleted, not tested.

**To finish it**, one of:

1. **Add a Defender exclusion** for the build and dist directories (needs admin).
   This is a security-posture change on the developer's machine, so it is the
   owner's decision to make, not something to do silently in a build script.
2. **Build on a machine or CI runner without that policy.**
3. **Ship from source** — `python -m wtr.gui` works today and needs no packaging.

Nothing else in Phase 3 depends on this. The GUI, the icon, and the spec are all
done; only the final link step is externally blocked.


---

# v0.0.2 — findings and decisions (2026-08-07)

## The deviation log was 93% our own noise

Measured on a real Jul 27 – Aug 1 run: **111 deviations, 84 of them `bad_duration`,
and only 6 inside the four windows the report covers.** The other 78 were Jan–Jun
problems from elsewhere in the 38,659-row YTD export, because `rows_from_dicts`
faithfully flags everything it sees and nothing scoped that to the report.

After scoping and aggregation: **111 → 30**, `bad_duration` **84 → 3**. Every
survivor is actionable.

`rows_from_dicts` is deliberately unchanged — `scripts/replay_samples.py` audits
whole sample exports through it. Scoping is presentation and lives in the portal
layer.

## Genuinely bad portal data worth fixing at source

- **`uhartley` has a leave record running backwards**: `to_date` 2026-07-03
  precedes `from_date` 2026-07-08. The portal accepted it.
- **Three time entries saved with no hours**: `quinlan` ×4 on 2026-07-10,
  `hjacobs` 07-29, `shaymilan` 07-31.
- **`eden.jamie` logged 43 h in one week and is not on the roster**, so his time
  counts nowhere. `lowell.bailey` likewise has leave but no roster entry.

## Billable columns — what is and is not usable

- **`DONOT_BILL` is empty on all 38,659 rows.** Never use it. If the team believes
  they are marking work non-billable through that field, the data is not landing
  and that is worth raising with whoever owns the portal.
- **`BILLABLE`** is the per-entry truth: 15,419 YES / 23,240 NO.
- **`CategoryBillable` disagrees with `BILLABLE` on 1,158 rows** (834 NO/true,
  324 YES/None), so it looks like a category default. Not used.
- Verified live: 506.71 billable + 790.36 non-billable = 1,297.07, matching the
  Grand Total to the penny across 50 members. **39.1% billable** that week.

## Why the logo looked wrong, and it was not the file

`assets/brand-logo.png` is genuinely transparent — 81% of sampled pixels have
`alpha=0`, so no white box is baked in. Its ink is **dark navy** (dominant
`rgb(64,96,128)`, plus `rgb(32,32,96)` and a warm `rgb(192,128,96)`), and the header
painted the medium-blue brand colour behind it. Dark-on-medium was the muddiness.
The header is now near-white with the brand colour as a bottom rule.

## Email: Outlook COM, and the constraint that comes with it

Measured on this machine: Outlook 16.0 installed, default account
`user@contoso.example`, `win32com` available. `smtp.office365.com` advertises
only `LOGIN XOAUTH2` — basic `LOGIN` is normally disabled on M365 and `XOAUTH2`
needs an IT-approved app registration. **Outlook COM avoids credentials and IT
entirely.**

**The weekly task runs only while the user is signed in to Windows** (`/RL LIMITED`,
no `/RU SYSTEM`). Outlook cannot be driven from a logged-out session. The user
confirmed this is acceptable. Do not "fix" it by adding a run-as user — that would
make it fail every week, silently.

## Two crashes worth remembering

- **`QPdfWriter` with no `QGuiApplication` crashes the interpreter** rather than
  raising. `_ensure_qt_app()` handles it — and must NOT force
  `QT_QPA_PLATFORM=offscreen`: on the real Windows platform the PDF embeds SegoeUI
  (3 font objects), under offscreen it embeds **none** and every string paints as an
  empty box. A textless PDF opens perfectly and contains no words. The font check
  therefore runs in a subprocess, because the test session forces offscreen.
- **A QGuiApplication created before a QApplication hard-crashes the first
  QWidget.** The full suite died at ~test 162 with exit 127 while every GUI file
  passed in isolation, which disguised it as a hang. `tests/conftest.py` now
  constructs the QApplication session-first.
