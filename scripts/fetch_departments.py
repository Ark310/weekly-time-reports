"""Read Department from each selected member's Edit page and update the roster.

The user list has no Department column and the list API returns an encrypted
payload, so the per-user Edit page is genuinely the only place this can be read.
`Edit User` navigates to a separate route, `/admin/users/{id}/edit` -- it is not a
modal, so we leave by navigating away. No field is typed into, no dropdown is
opened, and `Update User` is never clicked.

**Two rules the write obeys, both learned from the data:**

1. **A blank portal Department never overwrites a roster one.** Measured: `oakes`
   has no Department set on the portal while the roster correctly has him in
   Business Services -- that value came from the Department column of the sample
   export sheets, which is a better source than an unfilled form field. Copying the
   blank across would silently drop a member out of their team's totals.
2. **Only `department` is touched.** Not `included`, not `display_name`, not
   aliases. The roster is hand-curated and has been lost twice; a script that
   reaches beyond the one field it was asked about is how that happens a third
   time.

Only members currently SELECTED for reports are looked up, because they are the
ones whose department affects a published number. Every row is checked for
Organization == "Contoso" before its Edit button is touched.

Run:  python scripts/fetch_departments.py            # read and report, no write
      python scripts/fetch_departments.py --apply    # write the roster
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wtr.portal.browser import PortalBrowser              # noqa: E402
from wtr.portal.login import login                        # noqa: E402
from wtr.store import config as config_store              # noqa: E402
from wtr.store import roster as roster_store              # noqa: E402
from wtr.store.creds import load_password                 # noqa: E402

CONTOSO = "Contoso"
USERS_PATH = "/admin/users"
ROWS_PER_PAGE = "100"
MAX_LIST_PAGES = 12

# Read from the Edit page's own controls. Department is a custom button dropdown
# with no <select>; the rest are ordinary Angular form controls.
DEPARTMENT_JS = """() => {
    const label = [...document.querySelectorAll('label')]
        .find(l => l.textContent.trim().startsWith('Department'));
    if (!label) return null;
    const field = label.closest('.form-field') || label.parentElement;
    const span = field.querySelector('button span');
    if (!span) return null;
    // The placeholder is styled grey. Without this check the literal string
    // "Select Department" gets written into the roster as somebody's department.
    return span.className.includes('text-gray-400') ? '' : span.textContent.trim();
}"""


@dataclass(frozen=True)
class PortalDetail:
    username: str
    department: str
    team: str
    location: str
    active: bool
    user_id: str


def classify(entries, details: dict[str, PortalDetail], looked_up: list[str]):
    """Split the lookup into what to change, what matches, and what to leave alone.

    Pure, so the rules can be tested without a browser -- and these rules are the
    whole risk surface of this script.
    """
    by_username = {e.username: e for e in entries}
    changed, matched, blank_on_portal, missing = [], [], [], []
    for username in looked_up:
        entry = by_username[username]
        detail = details.get(username)
        if detail is None:
            missing.append(username)
        elif not detail.department:
            blank_on_portal.append((username, entry.department))
        elif detail.department == entry.department:
            matched.append(username)
        else:
            changed.append((username, entry.department, detail.department))
    return changed, matched, blank_on_portal, missing


def _goto_list(page, base: str) -> None:
    page.goto(f"{base}{USERS_PATH}", wait_until="domcontentloaded")
    page.wait_for_selector("table thead th", state="attached")
    if page.query_selector("select"):
        page.select_option("select", value=ROWS_PER_PAGE)
        page.wait_for_timeout(1200)


def _next_page(page) -> bool:
    """Advance one page, waiting for the first row's key to CHANGE, not sleeping.

    Same rule as wtr.portal.table: a fixed delay silently re-reads the same page.
    """
    button = page.query_selector('button[title="Next"]')
    if button is None or not button.is_enabled():
        return False
    first = page.query_selector("table tbody tr td")
    before = first.inner_text().strip() if first else ""
    button.click()
    for _ in range(60):
        page.wait_for_timeout(250)
        cell = page.query_selector("table tbody tr td")
        if cell and cell.inner_text().strip() != before:
            return True
    return False


def _find_row(page, username: str, u_col: int, o_col: int):
    """The row for `username`, or "__not-contoso__" if it belongs elsewhere."""
    for row in page.query_selector_all("table tbody tr"):
        cells = row.query_selector_all("td")
        if len(cells) <= max(u_col, o_col):
            continue
        if cells[u_col].inner_text().strip() != username:
            continue
        if cells[o_col].inner_text().strip() != CONTOSO:
            return "__not-contoso__"
        return row
    return None


def _read_detail(page, username: str) -> PortalDetail:
    def control(name: str, prop: str):
        selector = f"[formcontrolname='{name}']"
        if page.query_selector(selector) is None:
            return "" if prop == "value" else False
        return page.eval_on_selector(selector, f"e => e.{prop}")

    return PortalDetail(
        username=username,
        department=page.evaluate(DEPARTMENT_JS) or "",
        team=control("team", "value") or "",
        location=control("location", "value") or "",
        active=bool(control("isActive", "checked")),
        user_id=page.url.rstrip("/").rsplit("/", 2)[-2],
    )


def collect(page, base: str, targets: list[str], u_col: int, o_col: int,
            progress=print) -> tuple[dict[str, PortalDetail], list[str]]:
    details: dict[str, PortalDetail] = {}
    skipped: list[str] = []
    for number, username in enumerate(targets, start=1):
        _goto_list(page, base)
        row = _find_row(page, username, u_col, o_col)
        for _ in range(MAX_LIST_PAGES):
            if row is not None or not _next_page(page):
                break
            row = _find_row(page, username, u_col, o_col)

        if row == "__not-contoso__":
            progress(f"  [{number}/{len(targets)}] {username}: NOT Contoso — skipped")
            skipped.append(username)
            continue
        if row is None:
            progress(f"  [{number}/{len(targets)}] {username}: not in the user list "
                     f"(inactive users are hidden by default)")
            skipped.append(username)
            continue

        row.query_selector('button[title="Edit User"]').click()
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(1600)
        detail = _read_detail(page, username)
        details[username] = detail
        progress(f"  [{number}/{len(targets)}] {username}: "
                 f"department={detail.department or '(blank)'!r} "
                 f"team={detail.team or '-'} active={detail.active}")
    return details, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read Department from each selected member's Edit page.")
    parser.add_argument("--apply", action="store_true",
                        help="write the roster; without it, report only")
    parser.add_argument("--headless", action="store_true",
                        help="run Chrome hidden; shown by default")
    parser.add_argument("--limit", type=int, default=0,
                        help="only look up the first N members (for a trial run)")
    parser.add_argument("--only", action="append", default=[], metavar="USERNAME",
                        help="look up just this member (repeatable). Applying a "
                             "change re-reads the page first, so a targeted write "
                             "still verifies against the portal rather than "
                             "trusting a figure from an earlier run.")
    args = parser.parse_args(argv)

    cfg = config_store.load()
    me = cfg.get("username")
    if not me:
        print("No portal username configured.")
        return 2

    entries = roster_store.load_roster()
    targets = sorted((e.username for e in entries if e.included), key=str.lower)
    if args.only:
        wanted = {u.lower() for u in args.only}
        unknown = wanted - {t.lower() for t in targets}
        if unknown:
            # Refuse rather than silently look up nothing: a mistyped name would
            # otherwise report "0 changes" and read as confirmation.
            print(f"Not selected members of the roster: {', '.join(sorted(unknown))}")
            return 2
        targets = [t for t in targets if t.lower() in wanted]
    if args.limit:
        targets = targets[:args.limit]

    print(f"Roster: {len(entries)} member(s), {len(targets)} selected to look up")
    print(f"Signing in to {cfg['portal_url']} as {me} "
          f"({'hidden' if args.headless else 'VISIBLE'} browser)")
    print("Opening each member's Edit page to READ Department. "
          "Nothing is typed and Update User is never clicked.")
    print()

    with PortalBrowser(cfg["portal_url"], headless=args.headless,
                       slow_mo_ms=0 if args.headless else 120) as browser:
        login(browser, me, load_password(me))
        page = browser.new_page()
        _goto_list(page, browser.base)
        headers = [h.inner_text().strip()
                   for h in page.query_selector_all("table thead th")]
        u_col, o_col = headers.index("Username"), headers.index("Organization")
        details, skipped = collect(page, browser.base, targets, u_col, o_col)
        page.close()

    looked_up = [u for u in targets if u not in skipped]
    changed, matched, blank, missing = classify(entries, details, looked_up)

    print()
    print(f"--- Department matches the roster ({len(matched)})")
    print(f"--- Blank on the portal, roster value KEPT ({len(blank)})")
    for username, current in blank:
        print(f"    {username:22} roster keeps {current or '(none)'!r}")
    print(f"--- Would change ({len(changed)})")
    for username, was, now in changed:
        print(f"    {username:22} {was or '(none)'!r} -> {now!r}")
    if skipped:
        print(f"--- Not looked up ({len(skipped)}): {', '.join(skipped)}")
    if missing:
        print(f"--- Read failed ({len(missing)}): {', '.join(missing)}")

    # Location and Team are read anyway while the page is open, and both answer
    # questions that are otherwise open. Location especially: if no Contoso user is
    # Onshore, then Onshore holidays apply to nobody and the holiday_locations
    # question answers itself.
    locations: dict[str, list[str]] = {}
    teams: dict[str, list[str]] = {}
    for d in details.values():
        locations.setdefault(d.location or "(unset)", []).append(d.username)
        teams.setdefault(d.team or "(unset)", []).append(d.username)
    print(f"--- Location ({len(locations)} distinct)")
    for location, people in sorted(locations.items()):
        print(f"    {location:16} {len(people):3}  {', '.join(sorted(people)[:6])}"
              + (" ..." if len(people) > 6 else ""))
    print(f"--- Team ({len(teams)} distinct)")
    for team, people in sorted(teams.items()):
        print(f"    {team:22} {len(people):3}  {', '.join(sorted(people)[:5])}"
              + (" ..." if len(people) > 5 else ""))

    inactive = [d.username for d in details.values() if not d.active]
    if inactive:
        print(f"--- Marked INACTIVE on the portal but selected for reports "
              f"({len(inactive)}): {', '.join(inactive)}")

    if not args.apply:
        print("\nNothing written. Re-run with --apply to update the roster.")
        return 0
    if not changed:
        print("\nNo department differs. Nothing to write.")
        return 0

    path = roster_store.roster_path()
    backup = path.with_suffix(
        f".before-departments.{datetime.now():%Y%m%d-%H%M%S}.json")
    shutil.copy2(path, backup)
    updates = {username: now for username, _was, now in changed}
    roster_store.save_roster([
        replace(e, department=updates[e.username]) if e.username in updates else e
        for e in entries
    ])
    after = roster_store.load_roster()
    print(f"\nBacked up to {backup.name}")
    print(f"Updated {len(updates)} department(s). Roster now {len(after)} member(s), "
          f"{sum(1 for e in after if e.included)} selected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
