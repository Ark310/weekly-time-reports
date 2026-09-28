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

from wtr import __version__
from wtr.core.assemble import build_report
from wtr.core.calendar import monday_of, week_label, week_window
from wtr.core.model import Settings
from wtr.report.excel_writer import write_workbook
from wtr.store import config as config_store
from wtr.store import holidays as holiday_store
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
    parser.add_argument("--pdf", action="store_true",
                        help="also write a PDF of the same week beside the workbook")
    parser.add_argument("--headless-email", action="store_true",
                        help="write both outputs and email them to the configured "
                             "recipients, then exit. What the weekly scheduled "
                             "task runs; implies --pdf.")
    parser.add_argument("--to", action="append", metavar="ADDRESS", default=None,
                        help="send to this address instead of the configured "
                             "recipients (repeatable). For a test send: it leaves "
                             "email_recipients in the settings untouched.")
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


def _default_fetcher(settings: dict, monday: date, today: date,
                     *, code_provider=None):
    """Real portal fetch. Imported lazily so tests never need Playwright.

    `code_provider` is how the portal's two-factor prompt reaches a human. The
    GUI passes one that raises a dialog on the UI thread; every unattended
    caller -- plain `wtr run`, and the weekly `--headless-email` task -- passes
    nothing, and `login()` then refuses with a message saying what to do. That
    is deliberate: a scheduled run has nobody to answer, and hanging on a dialog
    no one will see is worse than failing while saying why.
    """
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
            login(browser, username, load_password(username),
                  code_provider=code_provider)
            rows, ledger_devs, records = fetch_ledger(
                browser, monday, Path(tmp), today)
            leaves, leave_devs = fetch_leaves(browser)
            calendar_entries, cal_devs = fetch_holidays(browser)
            users, user_devs = fetch_users(browser)
    deviations.extend(ledger_devs + leave_devs + cal_devs + user_devs)
    # One pull covers the current week and all three history windows.
    return rows, rows, leaves, calendar_entries, users, deviations, records


def _default_ticket_fetcher(settings: dict, *, code_provider=None):
    """Pull the All Tickets Report for the billable review.

    A SEPARATE session from `_default_fetcher` on purpose. It costs one extra login
    and one ~12s export, and it keeps the seven-element fetcher contract every fake
    in the suite matches, while making sure a slow or missing tickets report can
    never take the weekly report down with it.

    With two-factor live that second login costs a second code, about a minute
    after the first. Kept anyway, deliberately: merging the sessions to save one
    prompt would put the weekly report back at the mercy of the tickets export,
    which is the thing this separation exists to prevent.
    """
    from wtr.portal.browser import PortalBrowser
    from wtr.portal.login import login
    from wtr.portal.tickets import fetch_ticket_facts
    from wtr.store.creds import load_password

    username = settings.get("username")
    if not username:
        return {}, []
    with tempfile.TemporaryDirectory() as tmp:
        with PortalBrowser(settings["portal_url"],
                           headless=settings.get("headless", True)) as browser:
            login(browser, username, load_password(username),
                  code_provider=code_provider)
            return fetch_ticket_facts(browser, Path(tmp))


def _email_report(cfg: dict, report, workbook_path, pdf_path, *,
                  sender=None, override_to=None) -> int:
    """Email the two outputs to the configured recipients. Returns an exit code.

    Kept out of `run` so the unattended path has one obvious place to fail, and so
    a send failure is reported as a non-zero exit rather than a traceback — the
    scheduled task's exit code is the only signal anybody will see.
    """
    from wtr.core.calendar import week_label
    from wtr.notify.outlook import default_body, default_subject, send_report

    # `--to` overrides rather than appends: a test send must be able to go to one
    # address without also mailing the real distribution list.
    recipients = list(override_to) if override_to else (cfg.get("email_recipients") or [])
    if not recipients:
        print("No email recipients configured; skipping the send. Set "
              "email_recipients in ~/.contoso/wtr_settings.json, or pass --to.",
              file=sys.stderr)
        return 1

    week = week_label(report.window)
    attachments = [p for p in (workbook_path, pdf_path) if p is not None]
    try:
        send_report(
            to=recipients,
            subject=cfg.get("email_subject") or default_subject(week, __version__),
            body=default_body(
                week=week, members=len(report.members),
                billable=report.billable_total,
                nonbillable=report.nonbillable_total,
                deviations=len(report.deviations)),
            attachments=attachments,
            sender=sender or cfg.get("email_sender") or None)
    except Exception as exc:                    # noqa: BLE001 - report and exit
        print(f"Email failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print(f"Emailed {week} to {', '.join(recipients)}")
    return 0


def _billable_review(cfg, records, report, ticket_fetcher, users, *,
                     fetch_was_injected: bool = False):
    """Run the billable review. Returns (flags, note) and never raises.

    The review is an extra: if the tickets report cannot be had, the weekly numbers
    are still correct and still go out. The note carries the reason so a reader is
    never left wondering whether "nothing flagged" meant "nothing to flag".
    """
    from wtr.core.billable_review import review

    # Skipped when the caller injected a fetcher but no ticket fetcher: reaching
    # for the real portal fetcher here would make every test with a fake fetcher
    # open a browser and log in.
    if fetch_was_injected and ticket_fetcher is None:
        # None means "no review ran", which must not be reported as a clean week.
        return None, ""
    fetch = ticket_fetcher or _default_ticket_fetcher
    try:
        tickets, ticket_devs = fetch(cfg)
    except Exception as exc:                      # noqa: BLE001 - extra, not core
        return [], (f"The tickets report could not be fetched "
                    f"({type(exc).__name__}: {exc}), so the checks that need "
                    f"ticket status or age were skipped.")
    report.deviations.extend(ticket_devs)
    note = ""
    if not tickets:
        note = ("No ticket facts were available, so the checks that need ticket "
                "status or age were skipped. Entry size and single-ticket "
                "concentration are still reported.")
    return review(records, tickets, report.window, users=users), note


def run(argv: Sequence[str], *, fetcher=None, ticket_fetcher=None,
        today: date | None = None) -> int:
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
    # File what the portal showed us. The Holidays page only answers "what is
    # on it now", so a holiday that explains an old report's Regular Days can
    # simply stop being visible -- the Rules tab reads this history instead.
    # Never allowed to fail a run: see holiday_store.record.
    holiday_store.record(calendar_entries)
    report = build_report(
        ledger_rows=rows, leaves=leaves, calendar_entries=calendar_entries,
        roster=roster, monday=monday, settings=settings,
        prior_ledger_rows=prior_rows)
    report.deviations.extend(list(fetch_devs) + roster_devs)

    flags, billable_note = _billable_review(
        cfg, records, report, ticket_fetcher,
        [m.username for d in report.departments for m in d.members],
        fetch_was_injected=fetcher is not None)

    target = output_path(root, window)
    written = write_workbook(
        report, target, raw_records=records,
        billable_flags=flags,
        billable_note=billable_note)
    print(f"Wrote {written}")
    if flags:
        from wtr.core.billable_review import distinct_hours
        print(f"Billable review: {len(flags)} flag(s) over "
              f"{distinct_hours(flags):,.2f} h of internal non-billable time "
              f"(see the Billable Review sheet)")

    pdf_written = None
    if args.pdf or args.headless_email:
        from wtr.report.pdf_writer import write_pdf
        pdf_written = write_pdf(report, target.with_suffix(".pdf"))
        print(f"Wrote {pdf_written}")

    if args.headless_email:
        # The weekly task has its own recipient list, so a test send cannot mail
        # the whole team and editing one list cannot silently change the other.
        # --to still wins, then the schedule list, then the manual list.
        code = _email_report(cfg, report, written, pdf_written,
                             override_to=args.to
                             or (cfg.get("email_schedule_recipients") or None))
        if code != 0:
            return code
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
