"""Expand portal leave records into per-person-per-date absence weights.

This module replaces the manual sheet's `COUNTIF(A:G,"half day")`, which never matched
the string "HALF DAYS" and so required eight hand-typed overrides on the Jan 25-31
sheet. Weights come from dated records, so plural spellings and marker placement
stop mattering.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date

from wtr.core.model import Absence, Deviation, LeaveRecord, Settings

SUNDAY = 6

# lowercased portal leave type -> marker written into the cell
LEAVE_LABELS: dict[str, str] = {
    "leave": "ON LEAVE",
    "sick": "SICK",
    "half day": "HALF DAY",
}
HALF_DAY = "half day"


def _dates_in(record: LeaveRecord, window: Sequence[date]) -> Iterable[date]:
    """The window dates this record covers.

    Walks the SIX window dates and asks which the record spans, rather than walking
    the record and discarding everything outside the window. The old direction was
    unbounded: a `to_date` typo of 2099 walked ~27,000 days, four times per report,
    to arrive at the same six-date answer. Same result, and a typo now costs six
    comparisons instead of tens of thousands.
    """
    start, end = record.from_date, record.to_date
    return (day for day in window if start <= day <= end)


def _touches_window(record: LeaveRecord, window: Sequence[date]) -> bool:
    """Does this record's span overlap the window at all?

    Endpoints are normalised with min/max so a reversed range can still be tested —
    a reversed range cannot be iterated, but it can still be located. O(1), so a
    far-future to_date typo costs nothing.
    """
    start, end = min(record.from_date, record.to_date), max(record.from_date, record.to_date)
    return start <= window[-1] and end >= window[0]


def absence_by_user(
    leaves: Iterable[LeaveRecord],
    window: Sequence[date],
    holiday_dates: set[date],
    alias_map: Mapping[str, str],
    settings: Settings,
) -> tuple[dict[str, dict[date, Absence]], list[Deviation]]:
    """Resolve leave records to {canonical username: {date: Absence}}.

    Rules, all observed or agreed:
      * Leave and Sick weigh 1.0; Half Day weighs settings.half_day_weight.
      * Ranges expand per day and are clipped to the Mon-Sat window.
      * Saturday counts. Sunday never counts, even mid-range.
      * A date that is already a holiday is skipped, to avoid double-subtracting.
      * When records overlap on one date, the largest weight wins.
    """
    in_window = set(window)
    result: dict[str, dict[date, Absence]] = {}
    deviations: list[Deviation] = []

    for record in leaves:
        if record.to_date < record.from_date:
            if _touches_window(record, window):
                deviations.append(Deviation(
                    "bad_leave_range", record.user,
                    f"to_date {record.to_date} precedes from_date {record.from_date}; skipped"))
            continue

        user = alias_map.get((record.user or "").strip().lower())
        if user is None:
            # Only flag if it could actually have mattered for this window.
            if _touches_window(record, window):
                deviations.append(Deviation(
                    "unknown_leave_user", record.user,
                    f"{record.leave_type} {record.from_date}..{record.to_date} "
                    f"is not on the roster; not counted"))
            continue

        key = (record.leave_type or "").strip().lower()
        label = LEAVE_LABELS.get(key)
        if label is None:
            if _touches_window(record, window):
                deviations.append(Deviation(
                    "unknown_leave_type", f"{user} {record.leave_type!r}",
                    "unrecognised leave type; counted as a full day"))
            label = "ON LEAVE"
        weight = settings.half_day_weight if key == HALF_DAY else 1.0

        for day in _dates_in(record, window):
            if day not in in_window or day.weekday() == SUNDAY or day in holiday_dates:
                continue
            per_date = result.setdefault(user, {})
            existing = per_date.get(day)
            if existing is None or weight > existing.weight:
                per_date[day] = Absence(weight=weight, label=label)

    return result, deviations


def absent_days(per_date: Mapping[date, Absence]) -> float:
    """Column J for one person."""
    return float(sum(a.weight for a in per_date.values()))


def leave_weight_table(settings: Settings) -> list[tuple[str, str, float, str]]:
    """(portal leave type, marker in the cell, weight, note) for every leave type.

    Derived from LEAVE_LABELS and the settings rather than written out again for
    display, because a rules panel that describes the weighting from a second,
    hand-maintained list is a panel that will eventually describe it wrongly -- and
    the whole point of showing the rules is that a reader can trust them.

    The unrecognised-type row is included deliberately. It is not a hypothetical:
    the portal's leave type is free text, "HALF DAYS" plural was what broke the
    manual sheet's COUNTIF, and a reader needs to know that anything the tool does
    not recognise costs a FULL day rather than being ignored.
    """
    rows: list[tuple[str, str, float, str]] = []
    for key, label in LEAVE_LABELS.items():
        weight = settings.half_day_weight if key == HALF_DAY else 1.0
        note = ("from the Half-day weight setting above" if key == HALF_DAY
                else "a whole working day")
        rows.append((key.title(), label, weight, note))
    rows.append(("anything else", "ON LEAVE", 1.0,
                 "counted as a full day and reported as a deviation, never dropped"))
    return rows


# Rules that are decisions rather than numbers, stated once so the Rules tab and
# the docs quote the same words. Each is load-bearing and was arrived at from real
# data -- see absence_by_user and wtr.core.calendar.
WEIGHT_RULES: tuple[str, ...] = (
    "A leave range expands to one entry per day and is clipped to the Mon-Sat "
    "window.",
    "Saturday counts as a working day. Sunday never counts, even in the middle "
    "of a leave range.",
    "A day that is already a public holiday is skipped, so it is not subtracted "
    "twice.",
    "Where two leave records overlap on one day, the larger weight wins.",
    "Hours logged on a leave day are kept, not overwritten: the day columns still "
    "add up to the Grand Total, and the leave shows as a highlight and a note.",
)
