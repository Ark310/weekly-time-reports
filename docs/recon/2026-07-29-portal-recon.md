# Portal recon — portal.contoso.example (2026-07-29)

Guided session with Abdul. Everything below is **observed**, not assumed. Read-only
throughout; no record was created, modified or deleted.

## Auth & architecture

- Login: `https://portal.contoso.example/login` — Angular SPA. Username/password textboxes
  by accessible name, then "Sign In". Vendored flow already exists in the Incident
  Report Scraper (`portal/tradedesk_login.py`).
- Credential: Windows keyring service `ContosoKBScraper-TicketPortal`, user `AbdulK`.
- API host is separate: `https://portal.contoso.example/api/...`
- **The API cannot be called directly.** Two independent blockers:
  - Report execution uses an encrypted envelope:
    `GET /api/Reports/{id}/execute?payload=<base64 JSON>` where the JSON carries
    `encryptedKey`, `iv`, `encryptedData`, `authTag`, `timestamp`, `nonce`, `sessionId`
    (AES-GCM + anti-replay).
  - Plain endpoints (`/api/userholidays`) return **401** for cookie-only requests; the
    app sends a bearer token that is *not* stored as a readable JWT. localStorage holds
    obfuscated keys (`_sp_x7k2m9`, `_sp_u5j1v6`, `_sp_h4f6d1`, `_sp_r4n8p3`, `_sp_m3a5c8`)
    plus `sessionStorage.encryption_session_id`.
- **Decision: drive the UI with Playwright and let the app make its own authenticated
  calls.** Do not attempt to reproduce their crypto — it is deliberate hardening, and any
  reimplementation would break on rotation.
- Observed flakiness: the first `Reports/84/execute` returned **500**, the retry **200**.
  Extraction needs retry-with-backoff.

## Navigation map

```
Dashboard  /dashboard/dynamic
Tickets    /bugs
Incident   /bugs/report-incident
Time Ledger ▾
  Time Tracker        /timeledger/tracker
  View History        /timeledger/view
  Holidays & Overtime /timeledger/holidays        <- company holidays
  User Holidays       /timeledger/user-holidays   <- individual leaves
  Sprints             /timeledger/sprints
  Incident Report     /timeledger/incidents
  Resource Sheet      /timeledger/resource-sheet
Test Coverage ▾ ...
Queries    /queries
Reports    /reports  -> redirects to /reports/custom
Administration ▾
  Users        /admin/users        <- roster
  Departments  /admin/departments
  ... (Organizations, Projects, Categories, Priorities, Statuses, ...)
```

## 1. Time ledger  (report id **84**)

- `/reports/custom` → search "time" → row **Time Ledger Review (YTD)** → row action
  `button[title="View Data"]` (siblings are `Edit` and `Delete` — never touch those).
- Opens a modal that loads **all rows in one response** with client-side pagination
  ("Showing 1 to 25 of 36929 results"), and offers **`Export CSV`**.
- `Export CSV` writes the **full set** (verified: 36,930 lines = header + 36,929 rows,
  6.6 MB) — not just the visible page.
- For weeks before Jan 1, use **Time Ledger Review (Last Year)** (Abdul's instruction).
- CSV header (16 cols, no Department / Team_Lead):

```
Client,SupportId,TfsId,UserName,SupportDesc,TimeDesc,SupportCategory,TimeTask,
DURATION,BILLABLE,DONOT_BILL,ID,TASK_DATE,AssignedTo,CSQAOwner,CategoryBillable
```

- `TASK_DATE` is a raw ISO string: `2026-01-31T00:00:00`.
- The `Client"` stray quote in the historical samples was an **import artifact**; the
  portal emits clean `Client`.
- **Department is NOT in this report** → must come from the roster, joined on `UserName`.

### Validated against the Jan 25–31 sample

| Check | Result |
|---|---|
| per-user Grand Totals | **48 of 48 matched exactly**, 0 mismatches |
| rows in Mon 26 – Sat 31 window | portal **1,359** = sample's own export **1,359** |
| hours in window | portal **1,791.53** = sample **1,791.53** |
| sample sheet week total | 1,671.84 — differs only by excluded people |
| gap explained | `Alambert` 44.17 + `mtalbot` 32.62 + `perry` 26.90 + `wynn` 16.00 = **119.69** exactly |
| alias proven | portal `A.Patel` 16.25 = sheet `Duarte.Patel` 16.25 |

The sample workbooks' `export` sheets were **month** pulls (6,057 rows, Jan 1–31), and the
pivot filtered to the week.

## 2. Leaves — `/timeledger/user-holidays`

- Table: `ID | Type | From Date | To Date | User | Actions`. **819 records.**
- `User` is the **portal username** — same key as the ledger's `UserName`. No full-name
  mapping needed.
- **No status column** — there is no approved/pending/rejected. Every record is a fact.
- Types (from the Type filter, authoritative): **`Half Day`, `Leave`, `Sick`** — exactly three.
- Multi-day ranges are real (e.g. `quinlan` 7/27 → 8/7, 12 days, crossing a month).
- Dates render as `M/D/YYYY`.
- Sorted **newest ID first**; a single page of 100 covered only 9 Jul – 7 Aug 2026.
- Filters: Type (searchable multi-select w/ Select All / Clear / Apply), From Date,
  To Date, User — buttons carry `title="Filter by <Col>"`.
- Pagination buttons use **`aria-label`**: `First page`, `Previous page`, `Next page`, `Last page`.

## 3. Holidays — `/timeledger/holidays`

- Table: `Id | Name | Type | Date | Location | Actions`. **50 records**, spanning
  2019-10-05 → 2026-08-14.
- Types: **`Holiday` (48)`, `Working Day` (2)**.
- Locations: **`Offshore` (42), `Onshore` (3), `Karachi` (5)**.
- All 5 Karachi entries and both Working Day entries are from **2019** — including
  Offshore+Karachi is therefore inert for any current week.
- **Junk data present:** an Onshore "holiday" named `jhkhjkhjk4` on Thu 2025-12-11. Had
  Onshore been included it would have silently removed a day from that week.
- 2026 Offshore holidays: Feb 5, Mar 20, Mar 23, May 1, May 26–28, Jun 25–26, Aug 14.
- Pagination buttons here use **`title="Next"`** — *different from the leaves page*.
  Selectors must be per-page adapters, not one shared assumption.

### Holiday rule validated across all 7 sample weeks

`Regular Days = 4.86 − holidays(Offshore|Karachi) + workingDays`

| Week | Predicted | Sample sheet |
|---|---|---|
| Dec 1–5 2025 | 4.86 | 4.86 |
| Jan 4–10 | 4.86 | 4.86 |
| Jan 11–17 | 4.86 | 4.86 |
| Jan 18–24 | 4.86 | 4.86 |
| Jan 25–31 | 4.86 | 4.86 |
| **Feb 1–6** | **3.86** (Kashmir Day, Thu 5 Feb, Offshore) | **3.86 on all 50 rows** |
| Jul 6–11 | 4.86 | 4.86 |

## 4. Roster — `/admin/users`

- Table (14 cols, **no Department**): `Username | Name | Organization | Email | Admin |
  Project Admin | Active | External | Forced Project | Default Query | Notifications |
  Last Login | Created By | Actions`
- **298 active users across 30 organizations**; `Hide inactive users` is on by default.
- **No Organization filter exists** — must filter client-side on `Organization === 'Contoso'`.
  **78 Contoso users**, 62 of whom logged time YTD.
- Pagination buttons: `title="First Page" | "Previous" | "Next" | "Last Page"`.
- Row actions: `button[title="Edit User"]`, `button[title="Delete User"]`.

### The Edit page — how to read Department safely

- `Edit User` navigates to a **separate route**: `/admin/users/{id}/edit`. It is *not* a
  modal, so we exit by navigating away — no form interaction, no save risk. A `Cancel`
  button also exists alongside `Update User`.
- Fields present: Username, Password (blank), Confirm Password, First/Last Name, Email,
  Organization, Tickets Per Page, Default Query, Default Sprint Query, Forced Project,
  **Department**, **Team**, **Location**, CSQA Organizations, **Team Lead**, Signature,
  Active, Administrator, Use FCK Editor, Enable Popups, Can Mark Billable.
- `Department`, `Organization`, `Team Lead`, `Forced Project` are **custom button-style
  dropdowns** (not `<select>`). `Team` and `Location` are native `<select>`.
- **`<label for=>` is not wired up** — fields must be located structurally (by the
  label text's sibling container), not via label association.
- `Location` options are only **`Onshore` / `Offshore`** — there is **no Karachi user
  location**, so the Karachi holiday tag has no user counterpart.
- `Team` options seen: `DBA`, `KHI CSQA`, `TOR CSQA` (sub-team granularity; unused for A.Patel).
- Verified read for `A.Patel` (id 1449): Department **CSQA**, Location **Offshore**,
  Team Lead **Zeller Kendall**, Active **true** — which confirms the
  `Duarte.Patel → A.Patel` rename.

### Roster seeded offline (zero portal risk)

`UserName → Department` extracted from the `Department` column of the Jan 25–31 and
Feb 1–7 sample export sheets: **56 usernames, zero conflicts** across two months.

| Department | n | Members |
|---|---|---|
| Business Services | 9 | Alambert, oakes, mtalbot, perry, shaymilan, uma.bailey, upton, vance, xavier |
| CSQA | 7 | Duarte.Patel, finley, fparker, hjacobs, m.duarte, quinlan, zeller |
| Deployment | 6 | dallas.brooks, hayden, m.chen01, m.joss, m.peyton, skyler |
| Development | 17 | a.kendall, aellis, alex, brennan.morgan, hollis.yvonne, lindqvist, moretti, m.uma, ollie.selma, pryce, rafael.tanaka, Rory, Sterling.Ferris, upton.sandoval, whitaker.brooks, Wynn.Bailey, yardley |
| Management | 2 | gilmore, wynn |
| SQA | 15 | Brooks.Winslow, calloway.dallas, emerson.bailey, Greer, osborne, petrov.brooks, sam, s.lachance, taylork, slena, tremont, uhartley, wade.jamie, wexlertanaka, xavier.hugo |
| *(null)* | 1 | B.Bailey |

Only **8** of the 62 time-logging Contoso users still need an Edit lookup:
`A.Patel` (now known: CSQA), `A.Priya`, `eden.jamie`, `B.Bailey`, `fenwick`, `maddox`,
`M.Remy`, `nolan`.

### Open roster issues

- **Exclusion is not derivable from department.** `Alambert`, `mtalbot`, `perry`
  (Business Services) and `finley` (CSQA) sit in reported departments yet never appear on
  the published sheets, while `shaymilan` *is* a team lead and *does* appear. A per-person
  include flag is therefore required. Abdul: seed these four as **excluded**, correctable
  in the GUI.
- **Possible duplicate person:** `B.Bailey` = "Emerson Bailey" and `emerson.bailey` = "Emerson  Bailey"
  (double space). July sheet has `B.Bailey` under Development; `emerson.bailey` is SQA. Needs
  Abdul's ruling — two people, or one double-counted.
- **`m.peyton` logs time but has no Contoso user record** (was Deployment in Feb) —
  likely deactivated or moved organization.
- 16 Contoso accounts logged nothing YTD; several are system/test
  (`admin`, `portal_health`, `support`, `TFS`, `Contoso1`, `vance_test`, `AbdulK`).
- `Name` on the user list supplies the DS Attendance full-name mapping for free
  (`moretti` = Moretti Zion, `slena` = Tessa Lena, `petrov.brooks` = Petrov Brooks Radcliffe).

## Automation gotchas learned the hard way

1. **Never dispatch synthetic events on Angular controls.** Setting
   `select.value = '100'` + `dispatchEvent(new Event('change'))` on the leaves table made
   the pagination controls vanish from the DOM entirely. Use Playwright's
   `selectOption` / `click`, which dispatch trusted events.
2. **Open dropdowns install a full-screen backdrop** (`div.fixed.inset-0.z-40`) that
   intercepts pointer events — press `Escape` before clicking elsewhere.
3. **Paginate by waiting for content to change**, not a fixed delay: click Next, then
   poll until the first row's key differs.
4. Pagination selectors differ per page (`aria-label` vs `title`) — use per-page adapters.
