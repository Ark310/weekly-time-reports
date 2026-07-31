"""Expand portal leave records into per-person-per-date absence weights.

This module replaces the manual sheet's `COUNTIF(A:G,"half day")`, which never matched
the string "HALF DAYS" and so required eight hand-typed overrides on the Jan 25-31
sheet. Weights come from dated records, so plural spellings and marker placement
stop mattering.
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta

from wtr.core.model import Absence, Deviation, LeaveRecord, Settings

SUNDAY = 6

# lowercased portal leave type -> marker written into the cell
LEAVE_LABELS: dict[str, str] = {
    "leave": "ON LEAVE",
    "sick": "SICK",
    "half day": "HALF DAY",
}
HALF_DAY = "half day"


def _dates_in(record: LeaveRecord) -> Iterable[date]:
    day = record.from_date
    while day <= record.to_date:
        yield day
        day += timedelta(days=1)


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

        for day in _dates_in(record):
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
