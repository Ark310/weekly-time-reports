"""Compare the stored roster against the portal's Contoso user list. Reads only.

Answers four questions, and is explicit about a fifth it cannot answer:

1. Who is on the portal but not on the roster?      (joiners)
2. Who is on the roster but not on the portal?      (leavers, or a failed read)
3. Who is marked **Inactive** on the portal but is still selected for reports?
4. Whose display name has changed?
5. Whose **department** has changed? -- **not answerable from this page.**
   `/admin/users` has no Department column; it lives behind each user's Edit
   form. Opening ~80 edit forms to read it would mean navigating into the very
   screens that can modify a user, which is not something this tool does. The
   roster file remains the source of truth for department.

Point 3 is the one the tool is currently blind to. `merge_portal_users` reconciles
on username alone and never looks at `active`, so somebody who has left and been
deactivated stays selected and keeps appearing in the report with zero hours --
reading as a person who logged nothing rather than a person who is gone.

**This script writes nothing.** It prints a diff and stops. Applying any of it to
the roster is a separate, deliberate act -- the roster is hand-curated, it has been
lost twice, and nothing here is worth risking it for.

Run:  python scripts/audit_roster.py [--headless]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wtr.portal.browser import PortalBrowser              # noqa: E402
from wtr.portal.login import login                        # noqa: E402
from wtr.portal.roster import fetch_users                 # noqa: E402
from wtr.store import config as config_store              # noqa: E402
from wtr.store import roster as roster_store              # noqa: E402
from wtr.store.creds import load_password                 # noqa: E402


def _section(title: str, lines: list[str], empty: str) -> None:
    print()
    print(f"--- {title} ({len(lines)})")
    for line in lines or [f"    {empty}"]:
        print(line)


def audit(entries, users) -> dict[str, list[str]]:
    """The whole comparison, as pure data so it can be tested without a portal."""
    by_username = {e.username: e for e in entries}
    portal = {u.username: u for u in users}

    joiners = [
        f"    {u.username:24} {u.display_name:28} "
        f"{'Active' if u.active else 'INACTIVE'}"
        for u in sorted(users, key=lambda u: u.username.lower())
        if u.username not in by_username
    ]
    leavers = [
        f"    {e.username:24} {e.department or '(no department)':22} "
        f"{'selected' if e.included else 'excluded'}"
        for e in sorted(entries, key=lambda e: e.username.lower())
        if e.username not in portal
    ]
    # The gap this script exists for: deactivated on the portal, still selected.
    inactive_but_selected = [
        f"    {e.username:24} {e.department or '(no department)':22} "
        f"portal says INACTIVE, roster has them selected"
        for e in sorted(entries, key=lambda e: e.username.lower())
        if e.username in portal and not portal[e.username].active and e.included
    ]
    inactive_already_excluded = [
        f"    {e.username:24} {e.department or '(no department)':22} "
        f"inactive, already excluded -- nothing to do"
        for e in sorted(entries, key=lambda e: e.username.lower())
        if e.username in portal and not portal[e.username].active and not e.included
    ]
    renamed = [
        f"    {e.username:24} roster {e.display_name!r} -> portal "
        f"{portal[e.username].display_name!r}"
        for e in sorted(entries, key=lambda e: e.username.lower())
        if e.username in portal
        and portal[e.username].display_name
        and portal[e.username].display_name != e.display_name
    ]
    return {
        "joiners": joiners,
        "leavers": leavers,
        "inactive_but_selected": inactive_but_selected,
        "inactive_already_excluded": inactive_already_excluded,
        "renamed": renamed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compare the stored roster against the portal user list. "
                    "Reads only; writes nothing.")
    parser.add_argument("--headless", action="store_true",
                        help="run Chrome hidden; shown by default so the session "
                             "can be watched")
    args = parser.parse_args(argv)

    cfg = config_store.load()
    username = cfg.get("username")
    if not username:
        print("No portal username configured. Set one in the app's settings first.")
        return 2

    entries = roster_store.load_roster()
    print(f"Roster: {len(entries)} member(s), "
          f"{sum(1 for e in entries if e.included)} selected for reports")
    print(f"Signing in to {cfg['portal_url']} as {username} "
          f"({'hidden' if args.headless else 'visible'} browser)")
    print("Reading /admin/users — this page only, read-only. "
          "Edit User and Delete User are never clicked.")

    with PortalBrowser(cfg["portal_url"], headless=args.headless) as browser:
        login(browser, username, load_password(username))
        users, deviations = fetch_users(browser)

    active = sum(1 for u in users if u.active)
    print()
    print(f"Portal: {len(users)} Contoso user(s) — {active} active, "
          f"{len(users) - active} inactive")
    for dev in deviations:
        print(f"  ! {dev.kind}: {dev.subject} — {dev.detail}")

    if not users:
        # An empty read is a fetch failure, not everybody leaving. Saying so beats
        # printing every roster member as a leaver.
        print("\nThe Contoso user list came back EMPTY. That is a failed read, not "
              "80 people leaving — nothing below would be meaningful. Try again.")
        return 1

    result = audit(entries, users)
    _section("On the portal, not on the roster", result["joiners"],
             "none — every Contoso user is already on the roster")
    _section("On the roster, not on the portal", result["leavers"],
             "none — every roster member is still a Contoso user")
    _section("INACTIVE on the portal but still selected for reports",
             result["inactive_but_selected"],
             "none — no deactivated user is being reported on")
    _section("Inactive and already excluded", result["inactive_already_excluded"],
             "none")
    _section("Display name differs", result["renamed"],
             "none — every display name matches")

    print()
    print("Department was NOT checked: /admin/users has no Department column, and "
          "it lives behind each user's Edit form.")
    print("Nothing was written. The roster file is untouched.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
