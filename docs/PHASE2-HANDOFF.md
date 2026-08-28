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

*Reviewed and closed out in v0.0.11 (2026-08-27). What remains below needs someone
other than the code to decide it.*

**Closed:**

- ~~Conditional-format priority collision.~~ Fixed in v0.0.7 by
  `_renumber_conditional_priorities`, which sorts by existing priority (a stable
  sort, so pinned precedence survives) and renumbers sequentially. It turned out
  not to be cosmetic at all: duplicate priorities are what made Excel demand a
  repair before opening the workbook.
- ~~`_dates_in` is still unbounded.~~ Closed in v0.0.11. It now walks the six
  window dates and asks which the record spans, instead of walking the record and
  discarding the rest. A `to_date` typo of 2099 cost ~27,000 iterations four times
  per report to reach the same six-date answer; it now costs six comparisons.
- ~~Unknown-user deviation keying.~~ Closed in v0.0.11. The tally keys on the
  casefolded name and reports the first spelling seen, so `Nolan` and `nolan` are
  one deviation carrying all the hours. Two half-deviations was worse than it
  sounds: the figure that decides whether an unrostered person is worth chasing was
  wrong in both of them.
- ~~Minor test gaps.~~ Closed in v0.0.11: the location filter on the `Working Day`
  path, two `Working Day` entries deduping on one date, and `DeptRow(members=[])`
  all have tests. The Working Day filter is the Simcoe Day failure in the opposite
  direction — a leak there credits everyone with a day another location worked.
- ~~Split `wtr/core/metrics.py`.~~ Done: per-member math stayed in `metrics.py`
  (147 lines) and rollup orchestration moved to `assemble.py`.
- ~~Have the replay compare the rendered workbook.~~ Done:
  `rendered_member_values()` reads emitted cells, which is how the unfloored
  `=I-J` was caught. v0.0.11 taught it that the legacy sheets and the current
  writer use different letters for the same quantities.

**Still parked, with reasons:**

- **History-`N/A` residual.** `not user_hours and not user_absences` cannot
  distinguish "no data for this week" from "employed, present, logged nothing".
  Both become `N/A` and drop out of the non-compliance count, so three idle prior
  weeks hide the pattern that column exists to surface. **Fixing this properly
  needs the pull's real coverage dates**, which the engine is not given — inventing
  an answer without them would replace an honest `N/A` with a confident wrong
  number. Documented in the docstring and listed on the Validation tab.

**Needs a decision from the operator, not from the code:**

- **~89.6 hours from members with `included=False`.** PARTLY SETTLED in v1.0.1:
  `B.Bailey` was confirmed a real, separate person in Development and is now
  selected, so his 122.26 h reaches a total. `M.Remy`, `A.Priya`, `wynn` and
  `fenwick` remain excluded and unresolved. The tool reports them as a deviation on
  every run so the number is never silently lost.
- **Simcoe Day, and `holiday_locations`.** Simcoe Day (2026-08-03) is location
  `Onshore` while `holiday_locations` is `['Karachi', 'Offshore']`, so it was not
  taken off Regular Days on the Monday of a reported week. If onshore staff had the
  day off, their baseline for that week is wrong and they read as under-reporting.
  A settings decision. Since v0.0.11 the Rules tab lists such holidays and labels
  them "not in your holiday locations" rather than hiding them, so the question is
  now visible in the app instead of only in this document.

  **SETTLED in v1.0.1: leave the setting alone.** The backfill gives this a
  sharper answer than it had. Across the portal's
  whole seven-year calendar there are only **four `Onshore` entries**, and two of
  them are plainly not real holidays: `jhkhjkhjk4` (2025-12-11) and a lower-cased
  `christmas` (2024-12-25). The other two are Simcoe Day and an unnamed 2020-01-20.
  So `Onshore` is not a maintained location with a calendar we are wrongly ignoring
  — it is a barely-used one with two test rows in it. Adding `Onshore` to
  `holiday_locations` today would deduct a day for `jhkhjkhjk4`, which is worse
  than the problem it fixes. The real question is whether onshore staff should have
  a maintained calendar at all; until they do, the current setting is the safer
  one, and the Rules tab makes the omission visible rather than silent.
- **Blank `DURATION` in the portal's time-entry form.** Each blank contributes 0.0,
  so an affected week reads lower than it was, and the blanks concentrate in
  `Analysis` (49.4% of blanks against 25.6% of rows). The durable fix is making the
  field required in the portal, which is not ours to change.
- **Late entries, and whether Monday's report should be re-checked.** The report is
  run on Monday for the prior week, and hours entered afterwards do not appear in
  it. Measured on a real week: of five apparent shortfalls, **four were exactly
  this** — 19.86 hours across 5 person-days, 4 of them on the same Friday. Every
  surface now says so in words (the PDF's Appendix A, the Flags sheet, the app),
  which is the honest half. The other half — re-running or re-checking on, say,
  Wednesday — is a process choice about which number is the official one, and that
  is the operator's call to make.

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

**Spec correction, applied:** §6's formula table showed `K` as `=I4-J4`, which
contradicted §5's `max(I − J, 0)` and caused the Critical. The code has been correct since
Phase 1 and the table now reads `=MAX(I4-J4,0)`. As of v0.0.11 the spec's column table is
superseded by the operator's 24-column layout — see the v0.0.11 notes for the A–X mapping.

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


---

# v0.0.3 — findings and decisions (2026-08-07)

Prompted by feedback that the UI was not intuitive, the Email tab could not be
found, and the tables could not be expanded.

## The Email tab was not hidden — it was not painted

`QMainWindow, QWidget { background-color: ... }` also matches QTabBar. Setting any
property on a widget class hands its painting to Qt's stylesheet engine, which then
draws the sub-controls the sheet does not describe as plain rectangles. Measured on
the real Windows platform: **only the selected tab was drawn** (a grey `#a6a6a6`
pill) and every unselected tab rendered as blank white.

So the complaint was literal. Worse, on the Email tab *Home* was invisible too,
leaving no visible way back to the report. An earlier measurement — that the tab
bar needed 360px in a 340px pane and Email sat clipped past the edge — was real but
secondary; widening the pane alone would not have made it appear.

The same hijack had stripped every QLineEdit, QPlainTextEdit, QComboBox, table,
tree check indicator and scrollbar back to an unstyled default. That, not layout,
is what made the window read as unfinished. Every affected class is now styled
explicitly, still derived from `brand.py`.

**The general lesson for this codebase: a global `QWidget` rule is not free.** Any
widget class it touches must be styled deliberately, or it renders as whatever the
stylesheet engine's fallback happens to be.

## A use-after-free on every checkbox click

`SelectionTree._on_item_changed` called `refresh()`, and `refresh()` calls
`tree.clear()`. Reached from `itemChanged` — which Qt emits from the middle of
`QTreeWidgetItem::setData` — that destroys the very item Qt goes on using once the
handler returns. PySide6 confirms it directly: reading the item afterwards raises
`Internal C++ object already deleted`.

**It crashed roughly half of all full-suite runs** with an access violation whose
site moved between runs (`test_gui_widgets.py:117` one run, `:68` the next), which
is why it read as flakiness rather than a bug. Reading freed memory usually happens
to succeed.

A selection toggle can never change the tree's *structure* — only which boxes are
checked — so the handler now resyncs check states in place and destroys nothing.
Rebuilding was always doing more work than the event called for.

## Qt's Stretch resize mode cannot express "at least this wide"

A Stretch section ignores its declared width and *shrinks* when the columns do not
fit. The nine member columns need ~870px; the results pane offers ~950 at a 1400px
window, so "Department" was handed 80px and its own header rendered as `partme` —
while the line directly below it asked for a scrollbar instead of squashing, which
a Stretch section silently prevents. `minimumSectionSize` is no fix: it is global to
the header, so raising it to 170 would force every numeric column to 170 as well.

`preview._SlackTable` distributes the slack itself, never below the declared width,
and stops managing a column the user has dragged.

## Smaller measured findings

- **Qt's tab close button draws no icon on the selected tab** (the button exists
  and reports `isVisible()` true). Focusing a popped-out table therefore removed
  its only way of closing. Replaced with one we paint, which closes by widget
  identity — a captured index closes the wrong tab once an earlier one is gone.
- **`sectionResized` fires for programmatic width changes too.** Connecting before
  applying the declared widths marked the slack column "user-resized" during
  construction, after which it was never managed again.
- The last-run cache stores window-filtered **inputs**, not a finished report, and
  rebuilds through `build_report`. A restored report is therefore what today's code
  computes, not remembered numbers that could drift from it.


---

# v0.0.4 — the Export CSV timeout, measured (2026-08-12)

A run died with `Locator.click: Timeout 30000ms exceeded` on
`button:has-text("Export CSV")`, whose call log showed the locator resolving to
`<button disabled ...>` and 55 rounds of "element is not enabled".

## It is client-side rendering, not the portal

Measured live against report 84:

| what | when |
|---|---|
| `Reports/84/execute` request fired | 0.1s after the View Data click |
| its response | **2.9s, status 200** |
| Export CSV became enabled | **69.5s** (warm run) |

The server is not slow. The wait is the Angular app decrypting the AES-GCM
envelope and processing a report that returns its **full result set in one
response**. Four observations of that wait: **69.5s / ~135s / ~165s / >180s**.

So 30s could never have worked, and a 180s budget sits inside the real spread —
it passed at 153.4s and 184.6s total and failed at 191.8s on separate attempts.
`READY_TIMEOUT_MS` is 600s, about 3.6x the slowest wait seen. End-to-end export
then took **87.3s** for 7.1 MB / 39,549 records.

## Diagnostics worth keeping for next time

- **`wait_for(state="hidden")` is satisfied by an ABSENT element.** The old
  readiness check was `get_by_text("Loading...").wait_for(state="hidden")`, which
  passed instantly whenever that text never appeared. It was the only readiness
  check in `_open_report`, so a report that had not finished sailed through and
  failed 30s later at the click — *outside* the retry loop, defeating the retry
  that exists for the 500-then-200 flakiness.
- The modal carries exactly **one** Export CSV button, so `.first` was not picking
  a decoy. It also carries `Close` and `Refresh`, and **`Refresh` is disabled too**
  while loading — two disabled buttons and an empty grid is the "still rendering"
  signature. There is no parameter form and no "no data" message.
- No JS errors, no failed requests, nothing on the console. Silence here means
  "still working", not "broken".
- Probing `is_enabled()` needs the page's main thread, which is *blocked* during
  this work, so probes time out. That is why the probe has a short timeout and a
  timeout counts as "not ready" rather than as a failure.

## Retrying this wait is wrong, and the code now refuses to

`ExportNotReady` is not retried. The retry loop exists for a failed execute call,
which fails in seconds; the readiness wait has already spent its budget on
deterministic client-side work, so a retry pays the same two-to-three minutes to
reach the same answer — and would turn a 10-minute ceiling into 30.

## This gets worse every week — the durable fix is on the portal side

"YTD" grows all year: **36,929 rows (July) -> 38,659 (August) -> 39,549 now.** At
roughly a thousand rows a week that is ~65,000 by late December, and if render time
scales with rows the wait lands near 270s — still inside the 600s budget, but the
trend only goes one way, and it resets every January.

**Recommendation: ask whoever owns report 84 for a date-bounded variant** (the tool
only ever needs four weeks, plus Last Year for a January run). A report returning
~5,000 rows instead of 40,000 would make this step effectively instant and remove a
class of failure rather than widening a timeout around it.

## Known rough edge

The export step is now a 90s-to-3-minute wait per report, with up to two reports per
run, and the GUI's progress log does not move during it. It is not hung, but it
looks it. Surfacing a "still waiting, Ns" line would mean threading a callback
through `wait_for_export_button` -> `_open_report` -> `export_report` ->
`fetch_ledger` -> the worker's progress signal.


---

# v0.0.5 — bad durations explained, and two scheduling defects (2026-08-12)

## "bad_duration" was never a parsing problem

Measured on a full YTD export pulled the same day: **39,549 rows, of which 77
(0.195%) have a DURATION this code cannot read — and all 77 are the empty
string.** No "null", no junk text, no odd number formats, nothing for a parser to
handle better.

Two facts settle what an empty DURATION means:

- **Every one of the 77 is otherwise a complete entry.** Client, TimeTask,
  TimeDesc, SupportId, SupportDesc, AssignedTo and BILLABLE are all populated.
  These are not stray rows; they are real work someone described and did not time.
- **No row anywhere in the export stores 0.0.** The portal never records a zero, so
  empty cannot be read as "zero hours". It means the hours were never typed in.

So the old deviation text — `unreadable DURATION ''; counted as 0.0` — pointed the
operator at an export or parser fault that does not exist. The kind is now
**`missing_duration`**, and it says the entry has no hours recorded and that the
person's total is understated until it is filled in. `bad_duration` remains for a
DURATION that is genuinely not a number (the February export's literal `null`).

## Who and when

| | |
|---|---|
| affected people | **22 of 63** |
| spread | 4-16 per month across all eight months — a steady habit, not an incident |
| highest counts | quinlan 21, fparker 9, vance 7, a.kendall 6, lindqvist 5 |
| highest *rates* | vance 3.10%, Alambert 2.03%, quinlan 1.50%, lindqvist 1.19% |
| inside the four reported windows | 8 for the week of Aug 3; 6 for Jul 27 |

**It clusters by person-day.** Of 56 affected person-days, 11 carry more than one
blank: quinlan 2026-07-10 (4), moretti 2026-04-08 (4), vance 2026-06-02 (4),
lindqvist 2026-08-11 (4), Alambert 2026-01-19 (3), fparker 2026-04-27 (3). Three or
four blanks in a single day looks like someone logging a sitting's worth of tasks
and skipping the hours field each time — not one slip.

**It concentrates in one kind of work.** `Analysis` is **49.4% of the blanks against
25.6% of all rows**, while `Testing` is *under*-represented (6.5% against 17.2%).
Checked against the baseline precisely so this was not read as "Analysis is common".
Billable split is even (40 YES / 37 NO), so it is not a billing-code habit.

The reporting effect is a straight understatement: each blank contributes 0.0, so an
affected week reads lower than it was. fparker had three inside the Aug 3 window.

Worth raising with the affected people, or with whoever can make DURATION required
in the portal's time-entry form — that would end the class outright.

## The Check button reported a failure as an answer

Two defects behind "the check button doesn't work or give confirmation":

- **Every outcome rendered as one of two fixed strings**, so pressing Check a second
  time changed nothing on screen and read as a dead button. Each outcome now carries
  the time it was checked.
- **`except Exception: status = None` turned "we could not ask Windows" into "Not
  scheduled"** — the same text Windows produces when no task exists. Verified: an
  OSError from a missing `schtasks` was indistinguishable from a real answer. A
  failure now says so, and never claims a schedule state it did not read.

The button was wired correctly all along and `schtasks /Create` works on this
machine (verified with a throwaway task: registered, reported `Ready`, deleted). The
task genuinely did not exist — "Not scheduled" was true, just unconvincing.

## The weekly task would have opened the GUI instead of sending

`schedule.command_for_run()` registers `"<exe>" --headless-email`, and PyInstaller
builds `wtr/gui/__main__.py`, whose `main()` **ignored `sys.argv` entirely**. The
weekly task would therefore have popped the window open every Monday at 09:00 and
never sent a report. The entry point now routes any argument to `wtr.cli`.

A second trap sat behind it: **PyInstaller's windowed mode leaves `sys.stdout` and
`sys.stderr` as None**, and `wtr.cli` prints. Unguarded, the weekly run would have
died on its first `print` with an AttributeError nobody would ever see. Streams are
now pointed at `~/.contoso/headless.log`, which doubles as the only record an
unattended run leaves behind.


## v0.0.6 — the routing fix that only the frozen exe could catch

The v0.0.5 entry point called `wtr.cli.main(argv)`. **`wtr.cli.main` takes no
arguments** and reads `sys.argv` itself; `wtr.cli.run(argv)` is the one that takes
argv. The frozen exe died with `main() takes 0 positional arguments but 1 was
given` — and the unit test for that very routing had **stubbed `wtr.cli.main` with a
fake that accepted an argument**, so it passed. A test that mocks the seam it exists
to verify proves nothing about that seam. The test now drives the real CLI with
`--help` and asserts argparse ran; restoring the defect fails it.

**A windowed PyInstaller build turns any escaping exception into a MODAL dialog.**
Observed: "Unhandled exception in script" blocked a foreground run past a 180s
timeout. For the weekly task that is the worst outcome available — it would block
for ever behind a box nobody is logged in to see, so the run would neither finish
nor fail, and Task Scheduler would report it still running. The CLI path now logs
any traceback to `~/.contoso/headless.log` and exits 1. `SystemExit` still
propagates, so `--help` and `--version` stay successes.

Correction to the v0.0.5 note: the `sys.stdout is None` guard **did not fire** on
this build — the streams exist. It was not the cause of anything; it stays only
because PyInstaller's behaviour varies with version and build flags.

Verified against the rebuilt exe: `--help` prints the usage and exits cleanly with
no dialog and no crash log; a plain double-click still opens the window.


---

# v0.0.7 — the weekly email verified end to end (2026-08-12)

Ran the real unattended path (`--headless-email`) against the live portal. It works,
and it found one defect on the way.

## Outlook silently refuses long attachment paths

`Attachments.Add` fails beyond roughly 256 characters and reports it as
**"Path does not exist. Verify the path is correct."** — the file is right there.
Proved it with one file reachable by two paths: **272 characters failed, 52
succeeded.**

A real output path is ~165 characters, so the configured setup would not have hit
this. Fixed anyway: the margin is one nested folder deep, the send is unattended,
and that error message would cost an afternoon. `send_report` now stages an
over-long attachment into a short temp directory (copied, never moved — the
original is the user's report), preserving the basename so the recipient sees the
real filename, and removes the staging directory in a `finally` so a failed send
leaves nothing behind.

Re-verified under a *harder* condition than production — a 272-character output
path — so the staging path is genuinely exercised:

| | |
|---|---|
| whole run | 112s, exit 0 |
| in Sent Items | both attachments, xlsx 3,194 KB + pdf 57 KB |
| staging dirs left in temp | 0 |

`--to ADDRESS` (repeatable) was added to the CLI so a test send can go to one
address without editing `email_recipients`. It turned out unnecessary here, because
the configured recipient was already the operator's own address, but a test send
that mutates saved settings is a trap worth not having.

## What the live run flagged — 27 items, and two that change the numbers

**~90 hours are missing from the report.** Four people are on the roster with
`included=False` and logged real hours in this window:

| user | hours excluded |
|---|---|
| M.Remy | 35.31 |
| B.Bailey | 34.11 |
| wynn | 18.50 |
| finley | 1.72 |

They are excluded from every department, the Grand Total **and** the company-wide
figure, so the reported 1,424.22 total is understated by ~89.6 hours. Either give
them a department and include them, or confirm the exclusion is deliberate.

**Simcoe Day (2026-08-03) was not counted as a holiday.** It is location `Onshore`,
and `holiday_locations` is `['Karachi', 'Offshore']`, so it was excluded from Regular
Days — on the Monday of the reported week. If onshore staff had that day off, their
Regular Days baseline for this week is wrong and they will read as under-reporting.
This is a settings decision, not a bug.

Also standing: `eden.jamie` logged 18-43 hours in every one of the four windows and
is still not on the roster; `lowell.bailey`, `elliot.mika` and `n.bishop` have leave
records with no roster entry; and 12.67 hours were logged on Sunday 2026-08-02,
excluded from the six day columns by design.


---

# v0.0.8 — the billable review (2026-08-26)

## The opportunity, measured

`Contoso` is by far the largest "client" in the time ledger: **18,206 rows and
25,195 hours YTD at 20.0% billable**, where every real client runs 37-79%
(Wide World Importers 71%, Northwind 78.5%, Adventure Works 68%). In the week of Aug 17-22
alone, **562.4 of 636.5 Contoso hours were non-billable**.

The All Tickets Report — 60,239 rows, 12.4 MB, 12 seconds to export — makes that
sliceable. It carries `id`, `organization`, `status`, `status group`,
`days since reported` and `days since update`, and **432 of the 434 Contoso
tickets in that week matched by id**. Joining the two:

| signal | that week |
|---|---|
| most of the week on one internal ticket | 15 people, 345.8 h |
| ticket status is `Closed` | 181 entries, 251.9 h |
| ticket not updated in over 90 days | 119 entries, 168.4 h |
| single non-billable entry over 2.5 h | 27 entries, 94.7 h |
| **ticket belongs to a paying client** | **6 entries, 6.9 h** |

Distinct hours involved, counting each entry once: **285.4**.

Worst individual cases: `m.duarte` 91% of a 36.75 h week on internal ticket #47845,
every hour non-billable; `B.Bailey` 92% on #42310; `A.Patel` repeatedly logging 5-6 h
entries against #51983, **last updated 385 days ago**.

## Rules, as agreed

* **Over 2.5 h** means a single entry, not a daily or weekly total.
* **Concentration is measured against the person's TOTAL week**, not their internal
  time only — otherwise somebody with one small internal entry and a full week of
  client work reads as 100%.
* Concentration additionally requires that **some of it went unbilled**. Somebody
  assigned to one internal project full time and billing every hour has missed no
  opportunity, and flagging them is the noise that trains people to ignore the list.
* Billable entries and real-client work are never flagged.

## Things that would have quietly broken it

* **The portal spells the org `"Contoso "` with a trailing space** in the tickets
  report and `"Contoso"` in the time ledger. An exact match finds nothing, and the
  whole module would have reported "all clear" for ever.
* **`client_owned_ticket` carries the fewest hours (6.9 of 285)** yet is the only
  signal naming a client who could have been billed. Sorted by hours alone the most
  actionable rows landed near row 300, so that signal now sorts first regardless of
  size.
* **The per-signal totals overlap on purpose** — one entry on a closed, stale,
  client-owned ticket is three rows — so their sum is not an opportunity total.
  Both the sheet and the pane state a separate distinct-hours figure, and
  `distinct_hours()` excludes the concentration aggregate because it sums entries
  already counted individually.
* **The tickets fetch is a SEPARATE seam with its own browser session.** That keeps
  the seven-element fetcher contract every fake in the suite matches, and means a
  slow or missing tickets report cannot take the weekly report down with it. It is
  also **opt-in**: with a fake `fetcher` and no `ticket_fetcher`, the review is
  skipped rather than reaching for the real portal — otherwise every pipeline test
  would have opened a browser and logged in.
* **`None` flags means "no review ran"; `[]` means "ran, found nothing".** The sheet
  is written in the second case and not the first, so a skipped review never implies
  a clean week.

## Where it lives

A "Billable review" tab in the app (with a pop-out, like the other tables) and a
"Billable Review" sheet in the workbook, filterable and frozen. **Deliberately not
in the PDF** — agreed, to keep that a clean management summary.


---

# v0.0.9 — the billable review, narrowed by its own false positives (2026-08-26)

The first version produced 349 flags. Reviewing what they actually were changed four
rules, and the reasoning is worth keeping.

## Every client-owned flag was a false positive

All six, in one week, were **0.43 to 1.67 hours** of ordinary practice sitting beside
correctly billed client entries on the same ticket:

| ticket | org | the flagged entry |
|---|---|---|
| 78343 | Fabrikam | moretti 1.67 h, "addressing knowledge gap to dallas" |
| 77644 | Fabrikam | m.chen01 1.25 h, "View changes and Translation changes" |
| 78045 | Proseware | m.chen01 1.42 h, "Web config updates" |
| 55549 | Wide World Importers | calloway.dallas 1.65 h, "read different scenarios..." |
| 78202 | Adventure Works | m.uma 0.50 h, "Replicating Scenario and review issue sheet" |
| 78422 | Lucerne Publishing | skyler 0.43 h, "Scoping Requirements" |

Knowledge transfer, internal scoping, config work, reading documentation. The signal
could not tell that from miscoded billable work, so it now requires a single entry
over **3 hours**. On that week it then fires **zero** times — correctly.

Worth noting alongside: on #78202 nearly every entry is `BILLABLE='NO'` even with
`Client='Adventure Works'`, so non-billable is normal for UAT and release work. Non-billable
does not imply a missed opportunity.

## A closed ticket is only suspicious after it closed

Hours logged while a ticket was open, which closed later, are ordinary. The report
has no `closed on` column, so `last updated on` is the cutoff — it errs toward FEWER
flags, since a later administrative edit moves the cutoff forward. Measured on that
week: **25 entries (37.04 h) logged before the last update, 156 (214.90 h) after**.
Only the 156 are flagged now, down from 181.

## An aggregate of small entries is invisible to a per-entry rule

moretti was reported as flagged for "a 7-hour single entry". His largest single
internal entry that week was **1.67 h**; what existed was **8.09 h across six entries
on ticket #71738**. So the unit for that pattern is the PERSON: flagged when their
internal hours exceed their client hours, with their internal tickets as the
evidence. moretti's week was 9.76 h internal against 32.58 h client, so he is
correctly silent — he now has **zero** flags. The per-entry 2.5 h rule stays
alongside it.

Like concentration, this only fires when some of the internal time went **unbilled**:
a week spent on internal tickets and billed for is not a missed opportunity.

## Result

352 flags, 244.4 distinct hours, led by the person-level view — m.duarte 33.50 h on
#47845, B.Bailey 30.25 h on #42310. All six reported false positives gone, moretti
clear.

## Also in this version

* **eden.jamie joined the roster in Deployment**, seeded and added to the live file.
  He had been logging 18-43 h in every reported window while unrostered, so every one
  of those hours counted nowhere — not in Deployment, not in the Grand Total, not in
  the company figure.
* **The PDF's "Hours at risk" appendix is gone** and the glossary is now Appendix A.
  It repeated what the Validation and Billable Review sheets carry in sortable form
  while making a management summary read like a bug report.
* Confirmed, not changed: **the flags were already scoped to the reported week only**.
  `review()` filters on `report.window` before anything else. What spanned four weeks
  was the removed appendix's deviation list, with its `[07-27 to 08-01]` prefixes.


---

# v0.0.10 — copyable grids, a table export, and merged review rows (2026-08-26)

## Merging: the obvious key would have destroyed data

Two signals about the same time entry showed as two near-identical rows. The
tempting merge key is (person, ticket, hours) — and it is wrong. emerson.bailey logged
**two separate 0.47 h entries against ticket 74517 on consecutive days** (IDs 522678
and 522993), and one real group would have collapsed **34 distinct entries** into a
single row.

The ledger's `ID` column is unique per entry — verified, 42,038 distinct across
42,038 rows — so that is the merge key. The two person-level signals
(`internal_over_client`, `single_ticket_concentration`) carry no entry id because
they describe a whole week, so they merge with each other on (user, ticket) and
never into an entry row: one is a week, the other is one entry, and their hours mean
different things.

Result on a real week: **352 flags become 231 rows**, 113 of which carry more than
one reason. Nothing is lost.

## Copyable grids

Qt gives a table a selection and no copy at all — Ctrl+C simply does not exist until
you write it, which is why every figure in this app previously had to be retyped.
`wtr/gui/gridcopy.py` adds Ctrl+C and a right-click Copy to every grid: Members,
Deviations, Departments, Billable review, the roster editor and the selection tree.

* Tab-separated, because that is what spreadsheets paste as columns.
* Nothing selected copies the whole grid — someone pressing Ctrl+C on a grid they
  have not clicked into wants the grid, not silence.
* A leading `=` is escaped, for the same reason the workbook writer does it: the
  export really does carry a description beginning `=?iso-8859-1?Q?...`, and pasting
  that into Excel makes a broken formula.
* Tabs and newlines inside a cell are flattened, or a copied row silently changes
  shape when pasted.
* The shortcut is `WidgetWithChildrenShortcut`, not application-wide: several grids
  are open at once and an application shortcut would fire them all, last one winning
  the clipboard.

## Exporting the review

"Export this table to Excel" in the Billable review tab writes the rows as shown to
their own workbook, filterable and frozen, with a header line naming the week and
the time it was written — the file leaves the app, and on somebody's desktop a week
later a bare grid says nothing about which week it covers. The summary block is
deliberately not included: the table only, as asked. A failed write is reported
rather than raised; a traceback over a locked file would be out of proportion to a
convenience beside the real workbook.

## Two display fixes found by rendering it

* The Signal column was 210px and elided merged names —
  "Internal work outweighed client work + Most of the week on one ticket" is a real
  value, not a contrived one. Now 330px.
* The heading read "352 flag(s)" above a 231-row table. It now reports both, since
  the per-signal summary counts flags while the grid shows rows, and two numbers
  that disagree with no explanation read as a bug.


# v0.0.11 — the operator's 24-column layout, everywhere (2026-08-27)

The workbook, the PDF and the app were rebuilt onto the layout from the
hand-edited sample, `Contoso Time Ledger 08-17 to 08-22 with Edits and New
Columns.xlsx`, confirmed column by column before any of it was written.

## The roster was being destroyed by the test suite

Two separate bugs, both of which showed up to the operator as "my roster changes
go away and I have to start over again".

**The Save button did not persist the selection.** `selected` was per-run state and
`included` the persisted default, deliberately kept apart — but a Save button has to
mean "make what I am looking at the default", so `save()` now brings `included` into
line with `selected`.

**The test suite overwrote `~/.contoso/wtr_roster.json`.** The home-isolation
fixture was correct; its **teardown order** was not. Same-scope autouse fixtures are
finalised in reverse declaration order, so the `Path.home()` patch was undone
*before* `_close_widgets_after_each_test` closed its widgets — and `closeEvent` saves
the roster. A window whose state had been loaded from an empty temp home therefore
wrote the 57-entry seed over an 80-member curated roster, 29 exclusions and all.

Verified by mutation: dropping the new ordering dependency reproduces 80 → 57
exactly, on `test_a_failed_save_on_close_does_not_trap_the_user_in_the_app`.

A session-scoped canary now hashes the real store before and after every run and
fails the suite if it changed, so a future fixture mistake surfaces in the run that
causes it rather than as lost work days later.

## Two new columns, inserted mid-sheet

```
M  Actual Hours put in this Week  =SUM(B:G)
N  Difference                     =(L-M)*-1
```

`N` is signed so a **surplus reads positive** and only a shortfall goes red. The
plain subtraction (expected minus actual) puts the better outcome in the red, which
is the wrong way round for a column whose rule fires below zero — and it is exactly
the kind of thing that gets "simplified" away later.

`M` re-adds the six day columns **live in the cell** rather than copying `H`. Both
are the same number, and that is the point: `H` comes down the pivot from the hours
grid while `M` proves it from the day columns. A cached copy would agree with `H` no
matter what the days said.

Everything from the old `M` rightwards shifts two letters — the average is now `O`,
per-team `P`, prior weeks `Q`–`S`, the non-compliance count `T`, Team Count `V`, the
billable split `W`–`X`. `A`–`L` did not move. This is the opposite of the rule that
put Billable/Non-Billable at the far right, and deliberately so: the layout came from
the operator's own sheet, where `M` and `N` read as a pair with `L` beside them
("expected, actual, gap"), and a Difference column eight letters from the expectation
it measures is not the sheet they asked for.

## The department total that sat on the wrong row

In the hand-built sheet, Business Services' Actual Hours total was written on the
**CSQA row one block below**, while the Business Services row had no `M` at all. The
range was right — it summed Business Services' members — but the row was wrong, so
one team read as having logged another team's hours, and CSQA's own total was
nowhere.

Row and range are now one calculation derived from the block the department actually
occupies, so they cannot come apart. Of the two new columns only `M` appears on a
department row: a team's actual hours are worth totalling, a sum of per-person gaps
is not. Both `M` and `N` carry down to the Grand Total.

## Two tiers on the average, and why not `between`

Below 6.90 is red; 6.90 to 7.00 is amber. Both are expressed as `lessThan` rules with
the red one carrying `stopIfTrue`, **not** as `between(6.9, 7)`:

* Excel's `between` is inclusive at both ends, so `between(6.9, 7)` paints a clean
  7.00 amber.
* `between(6.9, 6.99)` leaves 6.995 — which displays as 7.00 but is a shortfall —
  with no colour at all.

Letting the red rule stop first partitions the range with no gap and no arithmetic on
the upper edge. `NEAR_MISS_BAND` lives in `wtr/core/report_flags.py` and is
re-exported by `brand`, so the workbook, the PDF and the app read one number.

## Formatting, as asked

A medium box around each department with hairlines inside it, bold and filled
department and Grand Total rows, wrapped headers on a 62pt row, right-aligned
numbers. The wrapping is what keeps the columns narrow: left alone, "Number of Non
Compliant weeks in Past 4 weeks" sets its column to the width of the sentence.

## The PDF matches, and each team is boxed

Same column order, abbreviated headings, and **a box around every team** so a reader
who knows nothing about the report can still see where one ends and the next begins.
The box is closed at a page break and reopened on the next page — a rectangle cannot
span pages, and one left open at the foot reads as a team continuing into the margin.

Appendix A now explains the Difference column, the boxes and both flag tiers, and a
test enforces that **every abbreviated heading is explained there**: an abbreviation
nobody documents is just noise on the page.

## The app shows the same columns

The Members grid carries the sheet's own headings, word for word, built from
`excel_writer.HEADERS` rather than a second hand-typed list — renaming a column in
the workbook fails the test until the app follows. The headings wrap to two lines on
screen and `gridcopy` flattens them back out, so Ctrl+C into Excel arrives under the
real headings on one line. Qt sizes a header to one line and clips, so the second
line needed an explicit minimum height.

Both tiers are on screen, and the Difference is tinted red whenever it is negative —
**independent of the average**, because someone can clear the daily average on a short
week and still owe hours against the week's expectation. Tying them would hide exactly
that case. The separate Deviations, Departments, Members and Billable Review tabs are
unchanged.

## A Flags sheet

The grid colours cells and cannot say why. `Flags` sits immediately after it: a
legend for each rule, a summary of what was found, then one row per highlighted cell
naming the person, the column letter, the figure and the condition it tripped.

Framed throughout as a list to check. On a measured week, **four of five apparent
shortfalls were hours entered on the Friday after the report ran** — the numbers were
right and the conclusion would have been wrong. It is written even on a clean week
and says "nothing" in words, because a sheet that disappears is indistinguishable
from a feature that broke.

The conditions live in `wtr/core/report_flags.py`, derived from the same thresholds
the conditional formatting uses. That is not decoration: building it surfaced a real
mismatch, where the prior-week columns were described as amber while the grid paints
`Q:S` red. A test now reads the **real** conditional formatting off a rendered sheet,
resolves the fill each flagged cell would get, and compares it against the severity
the flag claims.

The summary counts overlap on purpose — one member below the threshold is highlighted
in both `O` and `N` — and the sheet says so. Unsaid, the total reads as a headcount
and overstates the problem.

## Rules: the weight of a leave, and the calendar behind it

The Rules tab showed four spin boxes. It now answers the questions those numbers
raise, in the order the rules apply.

**Weight of a leave** — Leave 1.00, Sick 1.00, Half Day from the setting, and
anything unrecognised 1.00 *with a deviation*. That last row is not hypothetical: the
portal's leave type is free text, and `"HALF DAYS"` plural is what broke the manual
sheet's `COUNTIF`. A reader needs to know an unrecognised type costs a whole day
rather than being ignored. The table is derived from `wtr.core.absence`, not written
out again for display.

The decisions that are not numbers are stated too — Saturday counts, Sunday never
does even mid-range, a holiday is not subtracted twice, the larger of two overlapping
weights wins, logged hours on a leave day are kept. Unstated, each one looks like a
bug the first time somebody checks it.

**Public holidays**, below the weighting because that is the order they apply in.
Backed by a running history at `~/.contoso/wtr_holidays.json`: the portal's Holidays
page only answers "what is on it now", so a holiday that explains an old report's
Regular Days can simply stop being visible. Every real fetch files what it saw and
nothing is ever removed.

The list shows the window **either side of today**, not only what is ahead — "why was
last week 3.86 days" needs the holiday that just passed, and that is the question
somebody has while reading a report. A holiday outside the configured locations is
shown and labelled rather than hidden: Simcoe Day is Onshore-only and did not count
for the Onshore team, and dropping it from this list is how that goes unnoticed a
second time.

## The replay harness had to learn there are two layouts

The historical sample workbooks are files on disk and will never move; the writer's
layout changed. One shared set of column constants would have compared the legacy
average (`M`) against the new Actual Hours (`M`) — both plausible floats, so nothing
would have looked wrong. The constants are now named for what they *mean*, each side
brings its own numbers, and the comparison key is `"Average"` rather than a letter
that is not stable across the two.

Replay is unchanged at **506 documented legacy differences and zero renderer
differences**, verified against the same count before the layout change.

## Backfilling the holiday history

`scripts/backfill_holidays.py` seeds the history from the portal's own calendar in
one read, so it does not have to start at whichever week the tool was first run for.
The session is deliberately narrow and deliberately visible: it logs in, opens
`/timeledger/holidays`, reads it, and stops — the browser is shown unless
`--headless` is passed, and `--dry-run` reports without writing. A test asserts that
exactly one page is visited, so a second one fails the suite rather than being
discovered in a browser window.

Run against the live portal on 2026-08-27: **52 calendar rows, 50 holidays recorded,
spanning 2019-10-05 to 2026-08-26** — Offshore 43, Onshore 4, Karachi 3. Two
`Working Day` rows were read and correctly not filed as holidays, and nothing had an
unparseable date.

Two things the calendar itself shows, which are worth knowing before trusting it:

* **It has gaps.** One entry for all of 2021 and **none at all for 2022 or 2023**.
  Regular Days for those weeks were therefore computed against an unreduced
  baseline. Nothing can recover that now — the portal is the only record — but a
  historical average from those years should be read with it in mind.
* **`Onshore` is barely maintained.** Four entries in seven years, two of them test
  rows. See the Simcoe Day item above; this materially changes the answer.

This also corrected a claim in `wtr/store/holidays.py`: the page does carry history,
rather than only answering "what is on it now". The history is still worth keeping,
because that page is the portal's live working calendar and an entry can be edited
or removed at any time — but the original wording overstated the case, and a comment
that overstates its reason is one nobody trusts the next time.

## Verification

725 tests. Thirty-three mutations were run across this version's changes — the
signed difference, the department row placement, the live `SUM`, the stop-if-true
tier boundary, the team boxes, header wrapping, the flag severities, the clean-week
sheet — and every one was caught.


# v1.0.1 — LateIn/EarlyOut, the two flag tiers, and a UI audit (2026-08-28)

Named 1.0.1 rather than 0.0.12 at the operator's instruction. The engine has now
produced a correct weekly report against live portal data for several weeks, and
the version number should say so.

## The leave weighting had a hole, and a new type fell straight into it

The engine recognised three leave types — `leave`, `sick`, `half day` — and gave
**everything else 1.0**. The operator added a fourth on the portal,
`LateIn/EarlyOut`, and 38 records of it were live before the tool had ever heard
of the name.

Being late was therefore charged as **a whole day of approved absence**, and that
is wrong in the most damaging direction available. A day off lowers Expected Work
Days, which shrinks the divisor, which *raises* the average — so somebody who
turned up late read **better** than somebody who was punctual. Measured on the
08-17 week with the leave data held still and only the weight moved:

| | LateIn = 1 (before) | LateIn = 0 (after) |
|---|---|---|
| Company expected hours | 1,258.88 | **1,391.88** (+133.00) |
| Company Difference | +68.12 | **−64.88** |

Seven people who read clean are now correctly red: `quinlan` 7.60 → 6.03, `slena`
7.85 → 6.23, `tremont` 8.54 → 6.78, `uhartley` 14.25 → 6.87, `m.uma` 8.22 →
6.52, `wade.jamie` 8.29 → 6.59, and `whitaker.brooks` 9.43 → 6.99.

**Expected Hours go UP under the fix.** They were being wrongly pulled down. The
operator spotted that from the direction alone and was right to stop the build.

Weights now live in **one table** instead of an inline conditional, because an
inline conditional is exactly how an undeclared type came to cost a day:

```
Leave 1.0    Absent 1.0    Sick 1.0    Half Day (from settings)    LateIn 0.0
anything unknown 1.0, and it still raises a deviation
```

## Column Y: Number of LateIn/EarlyOut this Week

At the end of the workbook, the PDF and the app grid, with department and Grand
Total sums. Blank at zero, like the non-compliance count — a column of noughts
hides the rows that carry something.

Counted per **day**, not per record: `tremont` has two LateIn rows for 2026-08-24
(IDs 940 and 993) and that is one late day. It is tracked separately from the
absence map on purpose — that map keeps one entry per day at the largest weight,
so `xavier`, who was on a half day *and* late, would keep `HALF DAY` and lose the
late entirely. Both facts are recorded: 0.5 deducted, and 1 counted.

## The two flag tiers came from an invented constant

The operator set "Red-flag threshold" to **6.90** because 6.90 is the boundary
they think in: below it is a red flag, 6.90 or greater is amber. The code read
that setting as the *clean* bar and derived the red edge as `threshold − 0.1`, so
their 6.90 produced red below **6.80** and amber 6.80–6.89. Nobody chose 6.80 and
it appears in no setting.

Both edges were already configured, under their own names:

```
red     average <  red_threshold                   6.90
amber   red_threshold <= average < standard_hours   6.90 – 6.99
clean   average >= standard_hours                   7.00
```

so `NEAR_MISS_BAND` is gone. A constant invented to bridge two settings that
already meet is a third source of truth for a boundary that had two. The default
`red_threshold` moves 7.0 → 6.9; left equal to `standard_hours` it collapsed the
amber band to nothing, which is why the band had to be invented at all.

Column T and the prior-week columns Q:S now both key off `standard_hours`. They
were disagreeing — T counted below `red_threshold` while Q:S painted below the
number the amber rule used — so a week could be painted clean and counted
non-compliant anyway.

The Rules tab states all of it in numbers, in a table tinted in the same red and
amber the grid uses.

## The PDF prints the workbook's column names

It was **already landscape** — the abbreviations (`Reg`, `Abs`, `Rep`, `Diff`)
were simply short strings in the column table, not a width limit, and the note in
v0.0.11 saying otherwise was wrong. The full names are wider than their columns,
so the heading band wraps them and its height is **measured** from the tallest
wrapped name rather than guessed. Wrapped, never elided: an ellipsis is right for
a value and wrong for a heading, since "Approved Absent days for the We…" names
nothing.

## Identity, settled with the operator

* **`B.Bailey` and `emerson.bailey` are two different people** — separate emails,
  departments and teams on the portal. `B.Bailey` → Development (id 1562),
  `emerson.bailey` → SQA (id 1417). Their leave and ledger records were already
  cleanly separate. B.Bailey is now selected, so his 122.26 h reaches a total for
  the first time.
* **`m.chen` is `m.chen01`** — his portal email is literally
  `user@contoso.example`. HR files his leave under the shorter name, so
  `m.chen` is now an alias and one Half Day (ID 653) that counted for nobody now
  counts for him.
* `htheo` has left and is out of scope.

## Departments read from the portal

`scripts/fetch_departments.py` opens each selected member's Edit page and reads
Department. The user list has no such column and its API returns an encrypted
payload, so the Edit page is the only source. Nothing is typed, no dropdown is
opened, `Update User` is never clicked, and every row is checked for
`Organization == "Contoso"` **before** its Edit button is touched — a first
probe without that check landed on a Woodgrove Bank user.

Two rules the write obeys: a **blank** portal Department never overwrites a roster
one (`oakes` has none set on the portal while the roster correctly has him in
Business Services), and only `department` is touched. Run across all 45 selected
members: 43 matched, 2 differed — `hayden` Deployment → Development, `vance`
Business Services → **Database Administration**, a department the roster did not
have.

## Holiday history back-filled

`scripts/backfill_holidays.py` seeds the running history from the portal's whole
calendar in one read: **50 holidays, 2019-10-05 to 2026-08-26**. Two findings from
the calendar itself — it has **no entries at all for 2022 or 2023**, and `Onshore`
has four entries in seven years of which two are test rows (`jhkhjkhjk4`, a
lower-cased `christmas`). That last one settles the Simcoe Day question: adding
`Onshore` to `holiday_locations` today would deduct a working day for
`jhkhjkhjk4`.

## The UI, audited rather than restyled

Run against the Apple HIG reference set (installed at
`.claude/skills/apple-design-skill`, cloned not committed).

**Critical — contrast.** Disabled buttons were `#eeeeee` on `#b7bcd6`: **1.62:1**
against a 4.5:1 minimum. It mattered more than a disabled state normally would,
because Save Excel, Save PDF and Email report are all disabled until a report has
run — that was their everyday appearance, and the operator could not read what the
buttons would do. Now 4.90:1. Every text pair is measured and asserted in the
suite, with a test on the ratio helper itself so a buggy helper cannot pass
everything, and a test that the disabled state does not end up with *more*
contrast than the enabled one.

**High — legibility.** The four table buttons read "Open Members in a tab" and
were elided to "en Members in a". Now `Members`, `Departments`, `Deviations`,
`Billable review`, each with a minimum width from its own sizeHint.

**High — the Rules tab was unreadable**: three tables in a ~590px column, with
everything past the second spin box under the fold. It is a top-level tab now.
That move exposed a bug — the close-cross stripping loop was `for index in (0, 1)`,
so Rules arriving in front of Email left a stray close cross on a tab the user
cannot reopen. Driven off `PERMANENT_TABS` now.

**Medium — rhythm.** A five-step type scale (21/16/14/12/11) and one 4px spacing
unit replace padding set per-widget at 4, 6, 8, 10, 12 and 14.

## The People tab counts what the report will cover

"44 of 80 people selected, across 8 department(s)" above the tree, and "4 of 8"
beside each department. Both count the whole roster, not the filtered view — a
count that shrank as you typed would read as people being deselected. The count
sits in its own column rather than appended to the department label, which
round-trips through `_department_from_label`.

## Things caught by tests, and one test caught by a mutation

* The app heading wrapped **after the slash**, so it flattened to "LateIn/
  EarlyOut" on the clipboard and stopped matching the workbook heading it exists
  to mirror. A newline in a heading may only ever stand in for a space.
* A Sunday guard inside `late_instances` **could not fire** — the window it
  iterates is Mon–Sat by construction — and its test passed against a mutation
  that deleted the guard outright. Guard removed, test rewritten to assert the
  guarantee at its real source.
* A second test written for the heading rule turned out **self-referential**: it
  compared a derivation against itself and passed against the very mutation it
  was written for. Removed; the workbook-comparison test is what actually catches
  it.
* The People tree lost its member **names** when the "Selected" column arrived —
  Qt split the width evenly, leaving column 0 at checkbox width.

## Verification

779 tests. Mutation-verified across this version: the leave weights (9), the flag
tiers, the late count, the PDF and app columns, the contrast floor (2), and the
close-cross stripping. Replay unchanged at 506 documented legacy differences and
zero renderer differences. Excel opens the workbook with no repair prompt.
