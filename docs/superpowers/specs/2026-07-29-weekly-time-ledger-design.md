# Weekly Time Ledger Report — v0.0.1 design

**Date:** 2026-07-29
**Owner:** Abdul Khatri
**Scope:** Time Ledger weekly report only. Ticket reporting (the 3-page PDF deck) is
explicitly out of scope and gets its own spec.

Companion document: `docs/recon/2026-07-29-portal-recon.md` records every observed portal
fact this design rests on. Where this spec states a portal behaviour, the recon doc is the
evidence.

---

## 1. Purpose

Replace the manual weekly process — export a month of time-ledger rows, pivot them, hand-type
`ON LEAVE`/`HALF DAY` markers into blank cells, hand-maintain per-department divisors, and
hand-copy three prior weeks' averages — with a desktop app that produces the same workbook
from the portal, correctly, with every number traceable.

The report answers one question per person: **given the days they were actually available,
how many hours did they log per day, and is that below 7 too often?**

### Why the manual process needs replacing

Five defects were found in the existing workbooks, all consequences of hand-maintenance:

1. `COUNTIF(A:G,"half day")` never matches the string `"HALF DAYS"` (Excel `COUNTIF` matches
   whole cells), so eight rows on the Jan 25–31 sheet carry a hand-typed `Absent days`
   override. One row (`dallas.brooks`, `J=0.5`) has no marker in the row at all.
2. Department divisors are hardcoded (`=M3/6`, `=M42/14`). They happened to be right for
   Jan 25–31 but go stale: in the July week Business Services had 5 members and still
   divided by 6.
3. `M24=SUM(M25:M40)` covers 16 rows where Development has 17, silently omitting `yardley`
   (9.26) and dropping the department's per-head average from 8.00 to 7.45.
4. Leave markers are placed in whatever cell happens to be blank — usually column G
   (Saturday) — not on the actual leave date. `Absent days` is therefore right by luck.
5. Column S (`Ave in the past 4 weeks`) is populated on 3 of 55 rows, using two different
   formula shapes.

**Decision:** fix the arithmetic and log every deviation from legacy output, rather than
reproducing the bugs for continuity.

---

## 2. Validated ground truth

These were verified against real data before any code was written. They are not assumptions.

### Ledger extraction reproduces the source exactly

Slicing the portal's YTD export to Mon 26 – Sat 31 Jan 2026 versus the Jan 25–31 sample:

| Check | Result |
|---|---|
| per-user Grand Totals | **48 of 48 matched exactly**, zero mismatches |
| rows in window | portal **1,359** = sample's own export sheet **1,359** |
| hours in window | portal **1,791.53** = sample **1,791.53** |
| sheet week total | 1,671.84 |
| difference explained | `Alambert` 44.17 + `mtalbot` 32.62 + `perry` 26.90 + `wynn` 16.00 = **119.69**, exactly the gap |

The sample workbooks' `export` sheets were month pulls (6,057 rows, Jan 1–31); the pivot
filtered to the week. Our slice is byte-identical to theirs.

### The holiday rule holds across all seven sample weeks

`Regular Days = 4.86 − holidays + workingDays`

| Week | Predicted | Sample sheet |
|---|---|---|
| Dec 1–5 2025 | 4.86 | 4.86 |
| Jan 4–10 | 4.86 | 4.86 |
| Jan 11–17 | 4.86 | 4.86 |
| Jan 18–24 | 4.86 | 4.86 |
| Jan 25–31 | 4.86 | 4.86 |
| **Feb 1–6** | **3.86** — Kashmir Day, Thu 5 Feb, Offshore | **3.86 on all 50 rows** |
| Jul 6–11 | 4.86 | 4.86 |

### The username alias is proven, not inferred

Portal `A.Patel` logged 16.25 hours in the week; the sheet's `Duarte.Patel` shows 16.25.
The Edit page for `A.Patel` (id 1449) reads `Department: CSQA`, matching `Duarte.Patel`'s
seeded department. `Duarte.Patel` is absent from today's YTD export and `A.Patel` is absent
from the February seed — the rename happened between February and July.

---

## 3. Architecture

```
wtr/
  portal/     login.py  report_export.py  leaves.py  holidays.py  roster_reader.py
  core/       normalize.py  calendar.py  absence.py  metrics.py  model.py
  report/     excel_writer.py  brand.py  validation_sheet.py
  gui/        main_window.py  roster_editor.py  preview.py  worker.py
  store/      roster.py  settings.py
  assets/     contoso_logo.png  clock_icon.ico
```

**`core/` is pure.** It imports no Playwright, no PySide6, and performs no I/O. It accepts
plain dataclasses and returns a `WeeklyReport`. This is the constraint that makes every rule
unit-testable and lets the sample-week replay run with no browser.

**`portal/` uses per-page adapters, not one shared scraper.** The pages genuinely differ:
the leaves table's pager uses `aria-label="Next page"` while the users table uses
`title="Next"`. A single shared assumption would break on one of them.

Vendored from the Incident Report Scraper (proven against this same portal): the login flow,
`theme.py` with the Contoso palette, the non-secret JSON config pattern, keyring credential
loading, the GUI worker-thread pattern, and the PyInstaller spec.

### Module responsibilities

| Module | Does | Depends on |
|---|---|---|
| `portal/login` | authenticate once, share the browser context | Playwright, keyring |
| `portal/report_export` | run report 84 (and Last Year), click Export CSV, capture download | Playwright |
| `portal/leaves` | page `/timeledger/user-holidays`, return raw leave rows | Playwright |
| `portal/holidays` | read `/timeledger/holidays`, return raw calendar rows | Playwright |
| `portal/roster_reader` | list Contoso users; read Department per user from the Edit route | Playwright |
| `core/normalize` | parse CSV by header name, `TASK_DATE` → `date`, `DURATION` → float | — |
| `core/calendar` | resolve the Mon–Sat window; compute `Regular Days` | — |
| `core/absence` | expand leave records to per-person-per-date weights | — |
| `core/metrics` | build the grid, member rows, department rollups, history, flags | — |
| `report/excel_writer` | render the workbook with live formulas and conditional formats | openpyxl |
| `store/roster` | load/save roster, aliases, include flags | — |

---

## 4. Data acquisition

Login once at `https://portal.contoso.example/login` using the keyring credential
(service `ContosoKBScraper-TicketPortal`, user `AbdulK`). One browser, one context, shared
across all four extractions.

| Dataset | Source | Mechanism |
|---|---|---|
| Ledger | Custom report **id 84**, *Time Ledger Review (YTD)* | `/reports/custom` → search → `button[title="View Data"]` → wait for load → `Export CSV` → capture download → parse |
| Ledger (prior year) | *Time Ledger Review (Last Year)* | same, only when the 4-week window crosses 1 January |
| Leaves | `/timeledger/user-holidays` | set 100 rows/page, page until the first row's ID stops changing |
| Holidays | `/timeledger/holidays` | one page of 100 (50 records total) |
| Roster | `/admin/users` | set 100 rows/page, page all 298, **retain only `Organization === "Contoso"`** |
| Department | `/admin/users/{id}/edit` | navigate, read the Department control, navigate away |

### Why we drive the UI rather than the API

The API cannot be called directly, for two independent reasons:

- Report execution uses an encrypted envelope —
  `GET /api/Reports/{id}/execute?payload=<base64>` carrying `encryptedKey`, `iv`,
  `encryptedData`, `authTag`, `timestamp`, `nonce`, `sessionId` (AES-GCM with anti-replay).
- Plain endpoints return `401` for cookie-only requests. The app sends a bearer token that
  is not stored as a readable JWT; localStorage holds obfuscated keys
  (`_sp_x7k2m9`, `_sp_r4n8p3`, …) alongside `sessionStorage.encryption_session_id`.

This is deliberate hardening. Reimplementing it would be fragile and would break on any
rotation. Driving the UI lets the app make its own authenticated calls, and it is already
proven: one `Export CSV` click yielded all 36,929 rows (36,930 lines, 6.6 MB).

### Safety rules for the roster read — non-negotiable

1. **Read-only.** The Edit page is a route (`/admin/users/{id}/edit`), not a modal, so we
   exit by navigating away. `Update User` is never clicked. A `Cancel` button also exists.
2. **Contoso only.** Before clicking any row action, assert `Organization === "Contoso"`
   and that the username matches the intended target exactly. Refuse and log otherwise.
   The user list contains 298 people across 30 organizations — other companies' staff.
3. **Only the users we need.** Of 62 time-logging Contoso users, 54 already have a
   department from the offline seed. Only 8 require an Edit read.

### Extraction robustness

- **Retry with backoff on every portal step.** `Reports/84/execute` was observed returning
  `500` then `200` on retry.
- **Never dispatch synthetic DOM events on Angular controls.** Setting `select.value` plus a
  synthetic `change` event made the leaves pager vanish from the DOM entirely. Use
  Playwright's `selectOption`/`click`, which dispatch trusted events.
- **Press `Escape` before clicking outside an open dropdown** — they install a full-screen
  backdrop (`div.fixed.inset-0.z-40`) that intercepts pointer events.
- **Paginate by waiting for content to change**, not a fixed delay: click Next, then poll
  until the first row's key differs.
- **Locate Edit-form fields structurally.** `<label for>` is not wired to the inputs, and
  `Department`, `Organization` and `Team Lead` are custom button-style dropdowns rather than
  `<select>`. Find the label text, then its sibling control.

---

## 5. The calculation model

### Inputs

| Input | Fields |
|---|---|
| Ledger row | `UserName`, `DURATION`, `TASK_DATE` (+ `Client`, `BILLABLE`, `ID`, … carried for traceability) |
| Leave record | `user`, `type` ∈ {`Leave`, `Half Day`, `Sick`}, `fromDate`, `toDate` |
| Calendar entry | `name`, `type` ∈ {`Holiday`, `Working Day`}, `date`, `location` |
| Roster entry | `username`, `aliases[]`, `displayName`, `department`, `included` |

Leave records carry **no status field** — there is no approved/pending/rejected. Every
record is a fact and all of them count.

### Window

The report week is **Monday to Saturday, six columns, always**. Sunday is excluded from the
columns. Any Sunday hours found in range are counted in a validation-sheet line rather than
silently discarded, so the number is never lost without a trace.

### Step by step

```
1  Normalize     TASK_DATE "2026-01-31T00:00:00" → date(2026,1,31)
                 DURATION → float; unparseable → 0.0 and flagged
                 usernames resolved through the roster's alias map

2  Daily grid    cell[person][date] = Σ DURATION for that person and date
   H             Grand Total       = Σ across the six day columns

3  I  Regular Days   = baseline(4.86)
                      − count(type=Holiday,   location ∈ {Offshore, Karachi}, date in window)
                      + count(type=WorkingDay, location ∈ {Offshore, Karachi}, date in window)
                      Uniform for everyone. Baseline editable in the GUI.

4  J  Absent days    = Σ over window dates of the per-date weight:
                          Leave    → 1.0
                          Sick     → 1.0
                          Half Day → 0.5
                      · multi-day ranges expand to each date, clipped to the window
                      · Saturday counts; Sunday never counts
                      · a leave date that is also a holiday is SKIPPED
                        (the holiday already left I; counting both double-subtracts)
                      · a Half Day counts 0.5 even when hours were logged that day
                      · if several records hit one date, the largest weight wins

5  K  Days Reported  = max(I − J, 0)

6  L  Expected Hours = K × standardHours          (standardHours = 7)

7  M  Average        = H / K,  or "N/A" when K = 0
```

`standardHours` is a **single setting** driving both `L` and the red threshold, so the two
can never disagree.

### Department rows

```
day cells, H   = Σ of member rows
M_dept         = Σ of members' numeric M          (a sum of averages, matching legacy)
TeamCount      = count of members with a numeric M   (a fully-absent person drops out)
N              = M_dept / TeamCount
```

`TeamCount` reproduces all five sample divisors including SQA's 14, which is exactly "the
member count excluding `slena`, whose `M` is `N/A`". Unlike the hardcoded values it cannot
go stale.

### Grand Total row

```
day cells, H   = Σ of department rows
K, L           = Σ of member rows
M              = mean of all member numeric M
```

### The 4-week history block

The three prior Mon–Sat weeks run through steps 1–7 independently, using the same ledger
pull (extended with *Last Year* when the window crosses 1 January).

```
O, P, Q   that week's M for the person; "N/A" if they were not active that week
R         count of {M, O, P, Q} that are numeric and < 7;  BLANK when zero
S         mean of the numeric members of {M, O, P, Q};  populated ONLY when R > 0
```

Column headers for O/P/Q carry the week range, e.g. `01-12 to 01-17`.

### Filtering

Deselecting people or departments **recomputes** department rows, `TeamCount` and the Grand
Total over the selection, so the sheet always reconciles with itself. The unfiltered
company-wide figures are recorded on the validation sheet so the selection can still be read
in context.

### Worked verification

| Row | H | J | K | M |
|---|---|---|---|---|
| `oakes` | 7.02+6.58+7.03+7.50+7.50 = **35.63** | Half Day → 0.5 | 4.36 | 8.172 |
| `Duarte.Patel` | 7+6.75+2+0.5 = **16.25** | Leave + Half Day → 1.5 | 3.36 | 4.836 → `R=1` |
| `brennan.morgan` | **21.00** | 2 × Leave → 2 | 2.86 | 7.343 |
| `slena` | **0** | 5 × Leave → 5 | 0 *(legacy −0.14)* | `N/A` |
| Business Services | Σ members = **202.12** | — | — | — |
| Grand Total | Σ departments = **1671.84** | — | — | — |

All `H` and `M` values reconcile with the sample sheet. The only structural divergences are
the intended ones: `K` floored at zero, `J` derived from dated leave records instead of
`COUNTIF` over marker text, and the Development `SUM` range corrected.

---

## 6. Output workbook

Path mirrors the existing tree, with a consistent filename that is overridable per run:

```
<output root>\January 2026\January 25 - 31\Contoso Time Ledger 01-26 to 01-31.xlsx
```

### Sheets

**`General Report`** — columns A–T matching the historical layout.

| Col | Content |
|---|---|
| A | Department (bold) → member username |
| B–G | Mon…Sat dates, real date cells formatted `mm-dd-yy` |
| H | Grand Total |
| I–N | `Regular Days`, `Absent days`, `Days Reported`, `Expected Hours`, `Average Daily Rendered Hours`, `Ave Daily Hour per Team` |
| O–Q | prior three weeks' averages, headers carrying the week range |
| R | `Occurrence in the past 4 weeks` |
| S | `Ave in the past 4 weeks` |
| T | `Team Count` |

### Which cells are formulas and which are values

| Cells | Written as | Why |
|---|---|---|
| B–H day cells, Grand Total | values | pivot output |
| `I` Regular Days | value | resolved from the holiday calendar, which Excel cannot see |
| `J` Absent days | **value** | derived from dated leave records — this *is* the fix. A `COUNTIF` over marker text is the bug being removed |
| `K` Days Reported | `=MAX(I4-J4,0)` | the floor must be **in the formula**, not only in the model — writing `=I4-J4` lets Excel recompute `−0.14` for a fully-absent member and the Grand Total `SUM` absorbs it |
| `L` Expected Hours | `=K4*7` | |
| `M` Average | `=H4/K4`, or literal `N/A` when `K = 0` | |
| `T` Team Count | `=COUNT(M4:M9)` | `COUNT` counts numeric cells and ignores the `N/A` text, so it expresses "members with a numeric average" natively |
| `N` Ave Daily Hour per Team | `=M3/T3` | replaces the hardcoded `/6`, `/17`, `/14` — it can no longer go stale |
| `O`–`Q` prior weeks | values | computed from other weeks' data not present in this sheet |
| `R` Occurrence | value, blank when zero | the rule is "count of {M,O,P,Q} numeric and `< 7`", which no clean single formula expresses |
| `S` Ave in past 4 weeks | value, only when `R > 0` | |

Expressing `T` as `=COUNT(...)` and `N` as `=M/T` is the key auditability win: the two
numbers the manual sheet got wrong are now visibly, correctly derived inside Excel itself.

**`export`** — the raw portal CSV rows for the window, for traceability.

**`Validation`** — settings used (baseline, standard hours, half-day weight, red threshold,
`TeamCount` basis), holidays applied with names and dates, company-wide figures, Sunday
hours excluded, and the full deviation log.

### Formatting

| Element | Style |
|---|---|
| `M < 7`, `O:Q < 7` | red |
| `R > 1` | amber band; `R > 2` stronger red band |
| Leave / half-day cells | fill `FFFFEB9C`, text `FF9C5700` |
| A day with both hours and a half day | the **number** is kept, the cell is filled amber, and a cell note records the leave type |
| Department rows | bold |

Keeping the number and moving the marker into a note is the change that makes the day
columns reconcile to the Grand Total — the legacy sheet replaced the number with text and
lost it.

---

## 7. GUI

Single PySide6 window, vendored Contoso theme (brand `#51639e`, deep `#3f4f82`,
warm `#de9b6f`), Contoso logo in the header, **clock icon** for the executable.

| Control | Behaviour |
|---|---|
| Date range | "Last complete week" one-click, week picker, arbitrary start/end. Displays which four weeks will be pulled before running. |
| Person/department tree | Checkbox tree grouped by department, type-to-filter, whole-department toggles, named saved selections. |
| Roster editor | Username, display name, department, aliases, include flag. Unknown ledger usernames appear here for a decision. |
| Rules panel | Baseline `4.86`, standard hours `7`, half-day weight `0.5`, red threshold `7`, `R` bands. Values used are stamped into the Validation sheet. |
| Preview + deviations | The finished grid in-app, with unmapped usernames, undecided roster entries, holidays applied, Sunday hours excluded, and every legacy deviation — **before any file is written**. |
| Progress log | Per-step progress on a worker thread; copy/save log. |

Portal work runs on a worker thread; the UI never blocks. Long steps report progress
(the YTD export takes real time server-side).

---

## 8. Seeded state

Ships with a roster derived offline from the `Department` column of the Jan 25–31 and
Feb 1–7 sample exports — **56 usernames, zero conflicts** across two months:

| Department | n |
|---|---|
| Business Services | 9 |
| CSQA | 7 |
| Deployment | 6 |
| Development | 17 |
| Management | 2 |
| SQA | 15 |

Seeded decisions:

- `Management` (`gilmore`, `wynn`) — **excluded**
- `Alambert`, `mtalbot`, `perry` (Business Services) and `finley` (CSQA) — **excluded**,
  because every published sheet omits them. Correctable in the GUI. Note `shaymilan` is a
  team lead and *is* included, so lead status is not the exclusion rule — a per-person flag
  is genuinely required.
- `Duarte.Patel` → `A.Patel` — stored **alias**
- `A.Priya`, `eden.jamie`, `B.Bailey`, `fenwick`, `maddox`, `M.Remy`, `nolan` — departments
  unknown, flagged for the Edit pass (`A.Patel` already resolved to CSQA)
- Location is **not** used in v0.0.1: one calendar (Offshore + Karachi) applies to everyone.
  The portal's per-user `Location` field (`Onshore`/`Offshore` only — there is no Karachi
  user location) is captured during the roster read for future use but does not affect
  any calculation.

### First-run decisions surfaced in the deviation panel

Two questions could not be resolved from data and are **not** guessed:

1. **`B.Bailey` ("Emerson Bailey") vs `emerson.bailey` ("Emerson  Bailey", double space)** — two
   accounts with near-identical names. The July sheet places `B.Bailey` in Development while
   `emerson.bailey` is SQA. Either two people or one double-counted. The app presents both and
   asks whether to merge them as aliases or keep them separate.
2. **`m.peyton` logs time but has no Contoso user record** — he was Deployment in the
   February export, so he is likely deactivated or moved organization. The app asks whether
   to include him from the roster or treat him as departed.

Neither blocks a run; both appear as undecided until answered, and the answers persist.

---

## 9. Error handling

| Failure | Response |
|---|---|
| Login fails | Stop, report clearly, never retry blindly against a live portal |
| Portal step returns 5xx | Retry with backoff; surface the final error with the step name |
| Export CSV never downloads | Fail that step with the observed page state, don't half-write a workbook |
| Ledger username not on the roster | Flag in the deviation panel; do not silently drop or silently include |
| Roster row is not Contoso | Refuse the click, log it. A guard bug must never touch another org's record |
| `DURATION` unparseable | Treat as 0.0, count and report in Validation |
| `K = 0` (fully absent) | `M = "N/A"`, no division |
| Holiday and leave on the same date | Count the holiday only |
| Prior week unavailable (pre-Jan 1, no Last Year data) | `O/P/Q = "N/A"`; `R` counts fewer weeks; note it in Validation |

The governing principle: **nothing that affects a number is ever silently dropped.** It
either changes the number and appears in the deviation log, or it stops the run.

---

## 10. Testing

`core/` is pure, so the rules are tested directly with no browser and no fixtures beyond
plain data:

- `calendar` — baseline, single holiday, multiple holidays, Working Day offset, holiday
  outside the window
- `absence` — each leave type's weight, multi-day expansion, Saturday counted, Sunday
  skipped, range clipped to the window, leave-on-holiday skipped, overlapping records,
  half day with hours logged
- `metrics` — `K` floored at zero, `M = "N/A"`, `TeamCount` excluding `N/A` members,
  department and Grand Total rollups, `R` blank at zero, `S` only when `R > 0`
- `normalize` — ISO `TASK_DATE`, header-name lookup across the 14/16/18-column variants,
  alias resolution
- `excel_writer` — `K`/`L`/`M` formulas emitted, `T` emitted as `=COUNT(...)` over exactly
  the department's member rows, `N` as `=M/T`, conditional formats attached, a leave cell
  that has hours keeps its number and gains a note, and the emitted `SUM`/`COUNT` ranges
  cover every member row (the off-by-one that dropped `yardley`)

`portal/` adapters are tested against saved HTML fixtures, so no test hits the live portal.

**Sample-week replay** — a script (not a CI gate, per Abdul's call) that runs the five
sample weeks through `core/` from their own `export` sheets and diffs against their
`General Report`, explaining each deviation. Used to verify correctness during the build and
re-runnable on demand afterwards.

---

## 11. Out of scope for v0.0.1

- The 3-page ticket/roadmap/productivity PDF deck
- The `Hours Breakdown` billable pivot
- Per-person holiday calendars by location
- Reading `DS Attendance.xlsx` (leaves come from the portal; the user list's `Name` column
  already supplies the full-name mapping should it ever be needed)
- Writing anything back to the portal — the tool is strictly read-only, permanently
