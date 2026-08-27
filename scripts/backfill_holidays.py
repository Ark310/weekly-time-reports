"""Back-fill the public-holiday history from the portal's own calendar page.

The running history at `~/.contoso/wtr_holidays.json` starts empty and fills from
each report run, which means it only ever knows about weeks the tool has already
been run for. The portal's own Holidays & Overtime page, though, carries the whole
calendar back to 2019 in one paged table — so a single read backfills every holiday
that ever applied, and from then on ordinary runs keep it current.

Deliberately narrow, and deliberately visible:

* **One page.** It logs in and goes to `/timeledger/holidays`. Nothing else is
  opened, nothing is submitted, nothing is written back to the portal.
* **Visible by default.** The browser is shown unless `--headless` is passed, so
  the operator can watch exactly where it goes. Guided, not unattended.
* **Additive.** `holiday_store.record()` never removes anything, so re-running this
  is safe and re-reading the same calendar changes nothing.

Run:  python scripts/backfill_holidays.py [--headless] [--dry-run]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from wtr.portal.browser import PortalBrowser              # noqa: E402
from wtr.portal.holidays import fetch_holidays            # noqa: E402
from wtr.portal.login import login                        # noqa: E402
from wtr.store import config as config_store              # noqa: E402
from wtr.store import holidays as holiday_store           # noqa: E402
from wtr.store.creds import load_password                 # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Back-fill the public-holiday history from the portal.")
    parser.add_argument("--headless", action="store_true",
                        help="run Chrome hidden; shown by default so the "
                             "session can be watched")
    parser.add_argument("--dry-run", action="store_true",
                        help="read and report, but do not write the history file")
    args = parser.parse_args(argv)

    cfg = config_store.load()
    username = cfg.get("username")
    if not username:
        print("No portal username configured. Set one in the app's settings first.")
        return 2

    before = holiday_store.load()
    print(f"History before: {len(before)} holiday(s) at "
          f"{holiday_store.holidays_path()}")
    print(f"Signing in to {cfg['portal_url']} as {username} "
          f"({'hidden' if args.headless else 'visible'} browser)")
    print(f"Reading {'/timeledger/holidays'} — this page only, read-only.")

    with PortalBrowser(cfg["portal_url"], headless=args.headless) as browser:
        login(browser, username, load_password(username))
        entries, deviations = fetch_holidays(browser)

    holidays = [e for e in entries if e.entry_type.strip().lower() == "holiday"]
    working = [e for e in entries if e.entry_type.strip().lower() == "working day"]
    other = [e for e in entries
             if e.entry_type.strip().lower() not in ("holiday", "working day")]

    print()
    print(f"Read {len(entries)} calendar row(s): {len(holidays)} holiday(s), "
          f"{len(working)} working day(s)"
          + (f", {len(other)} of another type" if other else ""))
    if entries:
        span = sorted(e.day for e in entries)
        print(f"Spanning {span[0]} to {span[-1]}")
    for dev in deviations:
        print(f"  ! {dev.kind}: {dev.subject} — {dev.detail}")
    # Named rather than counted. A type we do not recognise is not filed as a
    # holiday, and silently dropping it is how a calendar rule goes missing.
    for entry in other:
        print(f"  ! unrecognised type {entry.entry_type!r}: "
              f"{entry.day} {entry.name} ({entry.location}) — not filed")

    if args.dry_run:
        print("\n--dry-run: nothing written.")
        return 0

    merged = holiday_store.record(entries)
    added = len(merged) - len(before)
    print(f"\nHistory after: {len(merged)} holiday(s) (+{added} new)")

    by_location: dict[str, int] = {}
    for entry in merged:
        by_location[entry.location] = by_location.get(entry.location, 0) + 1
    print("By location: " + ", ".join(
        f"{loc or '(blank)'} {count}" for loc, count in sorted(by_location.items())))

    configured = {str(loc) for loc in cfg.get("holiday_locations", [])}
    outside = sorted({e.location for e in merged if e.location not in configured})
    if outside:
        # Surfaced here as well as in the Rules tab. Simcoe Day is Onshore-only and
        # was not taken off Regular Days for the Onshore team; a location that is
        # recorded but never applied is worth seeing at the moment it is recorded.
        print(f"Recorded but NOT applied to Regular Days, because they are outside "
              f"your holiday_locations ({', '.join(sorted(configured)) or 'none'}): "
              f"{', '.join(outside)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
