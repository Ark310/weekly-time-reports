"""Remember the last report pulled, so reopening the app shows it immediately.

Stores the **inputs** rather than the finished report, and rebuilds through
`build_report` on load. That matters: a pickled report would break the moment a
field is added to `MemberRow`, and a saved-numbers snapshot could drift from what
the engine would now compute. Rebuilding means a restored report is always exactly
what today's code produces from that week's data — and it stays saveable and
emailable, not merely viewable.

Ledger rows and raw records are filtered to the four windows the report covers.
A whole year of records is ~38,000 rows and would make this cache tens of
megabytes; the four windows are a few thousand. The consequence, stated because it
is a real difference: a workbook re-saved from the cache has a window-scoped
`export` sheet rather than the full-year one the original run wrote.

Gzipped, because even four windows of records is a few MB of JSON and this file is
written after every run.
"""
from __future__ import annotations

import gzip
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from wtr.core.model import (
    CalendarEntry, LeaveRecord, LedgerRow, RosterEntry, Settings,
)

FILENAME = "last_run.json.gz"
SCHEMA_VERSION = 1


def cache_path() -> Path:
    return Path.home() / ".contoso" / FILENAME


class SnapshotUnreadable(Exception):
    """The cache exists but could not be used."""


def save_snapshot(
    *,
    monday: date,
    today: date,
    ledger_rows,
    leaves,
    calendar_entries,
    roster,
    selected,
    settings: Settings,
    records,
    path: Path | None = None,
) -> Path:
    """Write the inputs for one run. Overwrites any previous snapshot."""
    from wtr.portal.ledger import reported_window_dates

    covered = reported_window_dates(monday)
    target = Path(path) if path else cache_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "schema": SCHEMA_VERSION,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "monday": monday.isoformat(),
        "today": today.isoformat(),
        "settings": {
            "regular_days_baseline": settings.regular_days_baseline,
            "standard_hours": settings.standard_hours,
            "half_day_weight": settings.half_day_weight,
            "red_threshold": settings.red_threshold,
            "holiday_locations": sorted(settings.holiday_locations),
        },
        "selected": sorted(selected),
        "roster": [
            {"username": e.username, "display_name": e.display_name,
             "department": e.department, "aliases": list(e.aliases),
             "included": e.included}
            for e in roster
        ],
        # Window-filtered: a year of rows would make this cache enormous.
        "ledger_rows": [
            {"user": r.user, "day": r.day.isoformat(), "duration": r.duration,
             "billable": r.billable}
            for r in ledger_rows if r.day in covered
        ],
        "leaves": [
            {"user": l.user, "leave_type": l.leave_type,
             "from_date": l.from_date.isoformat(), "to_date": l.to_date.isoformat()}
            for l in leaves
        ],
        "calendar_entries": [
            {"name": c.name, "entry_type": c.entry_type, "day": c.day.isoformat(),
             "location": c.location}
            for c in calendar_entries
        ],
        "records": [
            dict(rec) for rec in records
            if _record_in_window(rec, covered)
        ],
    }

    blob = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    # Same atomic dance as the workbook: a half-written cache is worse than none,
    # because it would fail to load on every subsequent startup.
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_bytes(gzip.compress(blob))
    tmp.replace(target)
    return target


def load_snapshot(path: Path | None = None) -> dict[str, Any] | None:
    """Return the raw snapshot, or None when there is nothing usable.

    Returns None rather than raising for an absent, corrupt or
    wrong-schema cache: this is a convenience, and the app must always open. The
    only cost of a bad cache is that the user presses Run.
    """
    target = Path(path) if path else cache_path()
    if not target.is_file():
        return None
    try:
        payload = json.loads(gzip.decompress(target.read_bytes()).decode("utf-8"))
    except Exception:                              # noqa: BLE001 - cache is optional
        return None
    if not isinstance(payload, dict) or payload.get("schema") != SCHEMA_VERSION:
        return None
    return payload


def rebuild(payload: dict[str, Any]):
    """Rebuild (report, records, monday, saved_at) from a snapshot.

    Runs the real `build_report`, so a restored report is exactly what today's
    code produces from that week's data rather than a remembered set of numbers
    that could disagree with it.
    """
    from wtr.core.assemble import build_report

    settings = Settings(
        regular_days_baseline=float(payload["settings"]["regular_days_baseline"]),
        standard_hours=float(payload["settings"]["standard_hours"]),
        half_day_weight=float(payload["settings"]["half_day_weight"]),
        red_threshold=float(payload["settings"]["red_threshold"]),
        holiday_locations=frozenset(payload["settings"]["holiday_locations"]),
    )
    rows = [
        LedgerRow(r["user"], date.fromisoformat(r["day"]), float(r["duration"]),
                  billable=bool(r.get("billable", False)))
        for r in payload["ledger_rows"]
    ]
    leaves = [
        LeaveRecord(l["user"], l["leave_type"],
                    date.fromisoformat(l["from_date"]),
                    date.fromisoformat(l["to_date"]))
        for l in payload["leaves"]
    ]
    calendar_entries = [
        CalendarEntry(c["name"], c["entry_type"], date.fromisoformat(c["day"]),
                      c["location"])
        for c in payload["calendar_entries"]
    ]
    roster = [
        RosterEntry(e["username"], e.get("display_name") or e["username"],
                    e.get("department", ""), tuple(e.get("aliases", ())),
                    bool(e.get("included", True)))
        for e in payload["roster"]
    ]
    report = build_report(
        ledger_rows=rows, leaves=leaves, calendar_entries=calendar_entries,
        roster=roster, monday=date.fromisoformat(payload["monday"]),
        settings=settings, selected=payload.get("selected") or None,
        prior_ledger_rows=rows)
    return report, payload.get("records", []), \
        date.fromisoformat(payload["monday"]), payload.get("saved_at", "")


def _record_in_window(record: dict, covered: set[date]) -> bool:
    raw = record.get("TASK_DATE")
    if not raw:
        return False
    try:
        return date.fromisoformat(str(raw)[:10]) in covered
    except ValueError:
        # Unparseable dates are kept: rows_from_dicts reports them, and dropping
        # them here would hide a data problem from a restored report.
        return True
