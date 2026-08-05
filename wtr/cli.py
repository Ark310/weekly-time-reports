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
    # week_label already returns "01-26 to 01-31" -- exactly the filename form.
    name = f"Contoso Time Ledger {week_label(window)}.xlsx"
    return Path(root) / month_dir / week_dir / name


def _default_fetcher(settings: dict, monday: date, today: date):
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
            rows, ledger_devs, records = fetch_ledger(
                browser, monday, Path(tmp), today)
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
         fetch_devs, records) = fetch(cfg, monday, today)
    except SystemExit:
        raise
    except Exception as exc:                      # noqa: BLE001 - report and exit
        print(f"Fetch failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    try:
        stored = roster_store.load_roster()
    except roster_store.RosterFileUnreadable as exc:
        # Loud is right — this file holds hand-curated departments, exclusions
        # and aliases, and the save below would overwrite it. But an operator
        # deserves the reason and the path, not a traceback.
        print(f"Roster file unreadable: {exc}", file=sys.stderr)
        print("Nothing was written. Fix the JSON or move the file aside to "
              "start again from the seed.", file=sys.stderr)
        return 1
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
