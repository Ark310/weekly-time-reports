"""A running history of the public holidays the portal has shown us.

The portal's Holidays & Overtime page is a live list: it answers "what is on it
now". Measured, it does carry history -- 52 rows back to 2019 -- but it is the
portal's working calendar, editable by whoever maintains it, so an entry that
mattered to an earlier week can be corrected or removed at any time. A reader
looking at an old report would then have no way to see why somebody's Regular
Days were 3.86 that week.

So every run files what it saw, and nothing is ever dropped. The file grows by a
few dozen rows a year, which is nothing, and in exchange the Rules tab can always
show the calendar the reports were actually built against.

`scripts/backfill_holidays.py` seeds this from the portal's whole calendar in one
read, so the history does not have to start at whichever week the tool was first
run for.

Merged on (date, name, location), because that triple is what identifies a
holiday: the same name recurs annually, and one date carries different entries per
location -- Simcoe Day is Onshore-only, and that is exactly the kind of detail
that is invisible once the page has moved on.
"""
from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from datetime import date
from pathlib import Path

from wtr.core.model import CalendarEntry


def holidays_path() -> Path:
    return Path.home() / ".contoso" / "wtr_holidays.json"


def _key(entry: CalendarEntry) -> tuple[str, str, str]:
    return (entry.day.isoformat(), entry.name.strip(), entry.location.strip())


def _as_entry(record: dict) -> CalendarEntry | None:
    """One stored record back to a CalendarEntry, or None if it is unusable.

    Returns None rather than raising: this is a convenience history, and one
    malformed row -- a hand edit, a half-written file -- must not take the Rules
    tab down with it. The row is simply not shown.
    """
    try:
        day = date.fromisoformat(str(record["day"]))
    except (KeyError, TypeError, ValueError):
        return None
    return CalendarEntry(
        name=str(record.get("name", "")),
        entry_type=str(record.get("entry_type", "Holiday")),
        day=day,
        location=str(record.get("location", "")),
    )


def load(path: Path | None = None) -> list[CalendarEntry]:
    """Every holiday ever recorded, oldest first. Missing or corrupt file -> []."""
    target = Path(path) if path else holidays_path()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    records = data.get("holidays", []) if isinstance(data, dict) else []
    entries = [e for e in (_as_entry(r) for r in records if isinstance(r, dict))
               if e is not None]
    return sorted(entries, key=lambda e: (e.day, e.name, e.location))


def record(entries: Iterable[CalendarEntry], path: Path | None = None) -> list[CalendarEntry]:
    """Merge `entries` into the history and return the whole thing.

    Additive only. A holiday that has vanished from the portal stays in the file:
    it still explains a Regular Days figure on a report somebody may still be
    reading, and dropping it would quietly erase that explanation.

    A write failure is swallowed on purpose. This history is a convenience beside
    the report, and a locked or read-only home directory must not be the reason a
    week's report cannot be produced.
    """
    target = Path(path) if path else holidays_path()
    known = {_key(e): e for e in load(target)}
    for entry in entries:
        if entry.entry_type.strip().lower() != "holiday":
            continue          # Working Day entries are the opposite of this list
        known.setdefault(_key(entry), entry)

    merged = sorted(known.values(), key=lambda e: (e.day, e.name, e.location))
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(
            {"holidays": [{"day": e.day.isoformat(), "name": e.name,
                           "entry_type": e.entry_type, "location": e.location}
                          for e in merged]}, indent=2), encoding="utf-8")
    except OSError:
        pass
    return merged


def nearest(entries: Sequence[CalendarEntry], today: date,
            limit: int = 12) -> list[CalendarEntry]:
    """The `limit` holidays closest to `today`, returned in date order.

    A window either side of today rather than only what is ahead. Both questions
    a reader has are in that window: "why was last week only 3.86 days" needs the
    holiday that just passed, and "what is coming" needs the next ones. An
    upcoming-only list answers the second and silently drops the first, which is
    the one somebody actually has while looking at a report.

    Chosen by distance and then re-sorted by date, so the list reads
    chronologically even though it was picked by proximity.
    """
    if not entries:
        return []
    closest = sorted(entries, key=lambda e: (abs((e.day - today).days), e.day,
                                             e.name, e.location))[:limit]
    return sorted(closest, key=lambda e: (e.day, e.name, e.location))
