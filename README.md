# Weekly Time Reports

> A hand-maintained weekly timesheet workbook, rebuilt as a desktop app: pull the time ledger, leave and holidays from a support portal, and produce a traceable per-person hours report as Excel, PDF and a scheduled Outlook email.

![Python](https://img.shields.io/badge/Python-3.11+-blue?logo=python&logoColor=white)
![Playwright](https://img.shields.io/badge/Playwright-portal%20export-45ba4b?logo=playwright)
![Qt](https://img.shields.io/badge/PySide6-desktop%20GUI-41cd52?logo=qt)
![openpyxl](https://img.shields.io/badge/openpyxl-Excel-217346)
![Tests](https://img.shields.io/badge/tests-811%20passing-0a9edc)
![License](https://img.shields.io/badge/license-MIT-green)
![Built with Claude Code](https://img.shields.io/badge/Built%20with-Claude%20Code-d97757?logo=anthropic)

<!-- showcase:banner:start -->
> 🧭 Part of **Abdul Raqeeb Khatri's portfolio**: [📂 Hub](https://github.com/Ark310/portfolio) · [🌐 Site](https://portfolio.khatris.ca) · [💼 Experience](https://github.com/Ark310/experience)
<!-- showcase:banner:end -->

> 🧩 Now also part of [reporting-tools-suite](https://github.com/Ark310/reporting-tools-suite), the unified desktop app.

## Overview

Every week an analyst exported a month of time-ledger rows from the company **support portal**,
pivoted them in Excel, hand-typed `ON LEAVE` / `HALF DAY` markers into blank cells, kept
per-department divisors up to date by hand, and copied three prior weeks' averages across. The
report answers one question per person: *given the days they were actually available, how many
hours a day did they log, and is that below 7 too often?*

Before writing any code, the old workbooks were audited and **five arithmetic defects** turned up.
A `COUNTIF` never matched `"HALF DAYS"`, divisors had gone stale, a `SUM` range dropped a team
member, leave markers sat on the wrong dates, and the 4-week average was filled on 3 of 55 rows.
Weekly Time Reports replaces the process end to end. It pulls the data from the portal, computes
availability from real leave and holiday records, and writes the same workbook layout the team
already reads, **with every deviation from the legacy numbers logged** instead of silently
reproduced.

<!-- showcase:why-impact:start -->
## 💡 Why I Built It

Every week an analyst pivoted a month of time-ledger rows in Excel, hand-typed leave markers and kept divisors current by hand. An audit of the old workbooks found five arithmetic defects.

## 📈 Impact

- Replaced the manual workbook with a one-click run that outputs Excel, PDF and a scheduled Outlook email.
- Matched the legacy workbook 48 of 48 before cut-over, then logged every deviation instead of silently copying the old defects.
- Availability-aware hours from real leave and holiday records; the deviation log was cut from 111 to 30 on real data.
- 11 tagged releases in 31 days.

`48/48 legacy match` · `811 tests` · `11 releases`
<!-- showcase:why-impact:end -->

## Features

- **Portal extraction**: a Playwright session logs in (password from the Windows keyring, plus a two-factor code requested only when the portal asks for one), exports the time ledger via the portal's *Export CSV* report, and pages through users, leaves and the Holidays & Overtime calendar.
- **Availability-aware engine**: leave weights live in one table (Leave/Absent/Sick 1.0, Half Day from settings, LateIn/EarlyOut 0.0), holidays apply by location (Onshore / Offshore), and department averages use real headcounts.
- **Deviation log**: every place the result differs from the legacy method (bad durations, unknown users, excluded members who logged time) is written to a Validation sheet, not hidden.
- **Two flag tiers**: red below `red_threshold`, amber up to `standard_hours`, driven by settings.
- **Billable review**: billable vs non-billable split from the ledger's `BILLABLE` column, reconciled to the grand total by construction, plus a review pane for suspicious categories.
- **Outputs**: branded Excel workbook (the operator's 24-column layout), an A4 PDF with measured column widths, and a weekly Outlook email sent headless from a Windows Task Scheduler job.
- **Roster management**: departments, aliases (renamed accounts) and exclusions persisted to `~/.contoso/wtr_roster.json`. New portal users are merged in as *excluded* and flagged, and a corrupt roster is refused rather than overwritten.
- **Desktop GUI**: PySide6 window with a week picker, selection tree, copyable result grids, Rules / Departments / Email tabs, a background worker and a startup splash. The same engine also runs as a CLI.

## Tech Stack

| Area | Choice |
|------|--------|
| GUI | PySide6 (Qt 6) |
| Portal automation | Playwright (Chromium) |
| Workbook | openpyxl |
| PDF | Qt `QPdfWriter` / `QPainter` |
| Email + schedule | Outlook via COM, Windows Task Scheduler |
| Secrets | `keyring` (Windows Credential Manager) |
| Packaging | PyInstaller (`wtr.spec`) |
| Tests | pytest, 811 offline tests (+2 opt-in `live` tests) |

## Architecture

```mermaid
flowchart LR
    subgraph portal["wtr.portal (Playwright)"]
        L[login] --> LED[ledger CSV export]
        L --> USR[users / departments]
        L --> LV[leaves]
        L --> HOL[holidays]
    end
    subgraph core["wtr.core (pure, no I/O)"]
        N[normalize] --> A[absence + calendar] --> M[metrics] --> F[report flags]
        BR[billable review]
    end
    subgraph store["wtr.store"]
        R[(roster.json)]
        H[(holidays.json)]
        C[(settings.json)]
    end
    subgraph out["wtr.report / wtr.notify"]
        X[Excel workbook]
        P[PDF]
        E[Outlook email]
    end
    portal --> core
    store <--> core
    core --> out
    GUI[wtr.gui PySide6] --> portal
    CLI[wtr.cli] --> portal
```

`wtr.core` never touches the network or the filesystem, which is why most of the 811 tests run
in milliseconds against synthetic rows.

## Getting Started

```powershell
git clone https://github.com/Ark310/weekly-time-reports.git
cd weekly-time-reports
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium

# store the portal password once (never in a file)
python -c "import keyring, getpass; keyring.set_password('ContosoKBScraper-TicketPortal', 'YOUR_USERNAME_HERE', getpass.getpass())"

python -m wtr.gui                       # desktop app
python -m wtr --week 2026-08-17 --pdf   # CLI: one week, workbook + PDF
```

**Tests**: `python -m pytest` (live portal tests are opt-in: `python -m pytest -m live`).

**Build the exe**: `pip install pyinstaller pillow`, then `pyinstaller wtr.spec`.

## Configuration

| File | Purpose |
|------|---------|
| `~/.contoso/wtr_settings.json` | portal URL (`https://portal.contoso.example` placeholder), username, output folder, thresholds, email recipients |
| `~/.contoso/wtr_roster.json` | members, departments, aliases, inclusion. See [`examples/wtr_roster.example.json`](examples/wtr_roster.example.json) |
| `~/.contoso/wtr_holidays.json` | running holiday history (back-filled with `scripts/backfill_holidays.py`). See [`examples/wtr_holidays.example.json`](examples/wtr_holidays.example.json) |
| Windows Credential Manager | the portal password (`keyring`) |
| `assets/brand-logo.png` | placeholder wordmark; replace with your own logo |

With no roster file, the app starts from a built-in seed roster of fictional usernames. All
names in this repository, including tests, fixtures and docs, are fictional.

## Project Structure

```
wtr/
├── cli.py              # headless run: fetch → assemble → write (used by the scheduled task)
├── core/               # pure engine: normalize, absence, calendar, metrics, flags, billable review
├── portal/             # Playwright: login, ledger export, users, leaves, holidays, paging
├── report/             # Excel writer, validation/flags/billable sheets, PDF writer, branding
├── notify/             # Outlook email + Task Scheduler registration
├── store/              # settings, keyring lookup, roster, holidays, last-run cache
└── gui/                # PySide6 window, panes, worker thread, splash, palette
scripts/                # replay legacy samples, back-fill holidays, audit roster, fetch departments, icon
tests/                  # 811 tests; synthetic fixtures only
docs/                   # design spec, portal recon, phase plans, Phase 2 handoff + release notes
examples/               # synthetic roster and holiday files
```

## Project Journey

144 commits between **29 Jul 2026** and **28 Sep 2026**, tagged `v0.0.2` → `v1.0.1`, then v1.0.2.

| Version | Date | Milestone |
|---------|------|-----------|
| Phase 1 (v0.0.1) | 29–31 Jul | Recon of the portal and the legacy workbooks; design spec; the pure engine, reproducing the legacy week to **48 of 48 per-user totals** and logging the five defects instead of copying them. |
| Phase 2 | 4 Aug | Portal layer: ledger via *Export CSV*, users, leaves, holidays. Whole-branch review fixed two Critical and two Important findings. |
| Phase 3 | 5–6 Aug | PySide6 GUI, branding, PyInstaller exe. |
| **v0.0.2** | 7 Aug | Deviation log cut from **111 to 30** on real data (bad durations 84 → 3); billable split; branded PDF; weekly Outlook email + scheduled task. 460 tests. |
| v0.0.3 | 7 Aug | Keyboard-navigable UI; fixed a use-after-free on the checkbox click path. |
| v0.0.4–v0.0.7 | 12 Aug | Export-CSV wait sized to the measured render time; the frozen exe routes scheduled runs to the CLI and logs crashes instead of hanging on a dialog; email verified end to end (Outlook long-path staging). |
| v0.0.8–v0.0.11 | 26–27 Aug | Billable review (then narrowed after real false positives), PDF rework, a workbook-corruption fix, copyable grids, and the operator's 24-column layout everywhere. |
| **v1.0.1** | 28 Aug | LateIn/EarlyOut had been charged as a whole day of absence, so seven people read clean who were not. Weights moved to one table, the two flag tiers came straight from settings, and a UI contrast audit took disabled buttons from 1.62:1 to 4.90:1. |
| post-1.0 | 9 Sep | The week field can no longer drift a year. |
| v1.0.2 | 28 Sep | The portal started asking for a 6-digit authenticator code. The code is requested only when the portal asks for it, because it expires in 30 seconds. A refused code is retried with a fresh one, and the code page is no longer mistaken for a successful sign-in. |

**Lessons from the history:** reproducing the legacy numbers exactly *first* (48/48) made every
later deviation defensible. Waits sized from measured render times beat fixed sleeps. A packaged
GUI exe launched by Task Scheduler must never open a modal dialog, so scheduled runs go through
the CLI instead.

## 🤖 Built with AI

Built with [Claude Code](https://claude.com/claude-code) using a recon → spec → phased plan →
test-driven implementation → whole-branch review workflow. The spec, the portal recon and all
four phase plans are in [`docs/`](docs/).

- **27** Claude Code sessions
- **144** commits, all co-authored with Claude; **47** already carried a Claude (Opus) co-author trailer in the original history
- **11** tagged releases in 31 days
- **811** tests passing, about **10,200** lines of application Python and **11,200** lines of tests

Claude did the portal reconnaissance, wrote the spec and plans, and implemented each task behind
tests. The operator supplied real weeks to verify against and ruled on every judgement call
(who stays excluded, which flags are real, what the columns are called). Those rulings are
recorded in the handoff doc, not buried in code.

## License

MIT. See [LICENSE](LICENSE).

<!-- showcase:footer:start -->
---

<p align="center"><a href="https://github.com/Ark310/portfolio">← Back to the portfolio hub</a> · <a href="https://portfolio.khatris.ca">Interactive site</a> · <a href="https://github.com/Ark310/experience">Experience</a></p>

**Related projects:** [Resource Matrix](https://github.com/Ark310/resource-matrix) · [Support Portal Dashboard Widgets](https://github.com/Ark310/support-portal-dashboard-widgets) · [Weekly Ticket Status Reporter](https://github.com/Ark310/weekly-ticket-status-reporter)
<!-- showcase:footer:end -->

## Author

**Abdul Raqeeb Khatri** · [GitHub @Ark310](https://github.com/Ark310)

<sub>Employee names, departments, clients and the portal host in this repository are fictional placeholders. The real roster, leave and holiday exports, error dumps and sample outputs were excluded from every commit.</sub>
