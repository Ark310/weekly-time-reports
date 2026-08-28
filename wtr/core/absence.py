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
    "absent": "ABSENT",
    "sick": "SICK",
    "half day": "HALF DAY",
    "latein/earlyout": "LATE IN / EARLY OUT",
}
HALF_DAY = "half day"
LATE = "latein/earlyout"

# How much of a working day each type removes from the baseline. ONE table, read by
# the engine, the Rules tab and the docs alike -- the weight used to be an inline
# conditional, which is how a type nobody had told the engine about ended up
# costing a full day.
#
# LateIn/EarlyOut is 0 on purpose and it is the whole point of the type: being late
# does not excuse the day, it means less of it was delivered. Weighted anything
# above zero it would SHRINK Expected Work Days, which raises the average and makes
# a late person read better than a punctual one. Measured before the fix: it would
# have moved quinlan from 6.72 (red) to 7.60 (clean) without her working a minute more.
#
# `half day` is absent from this table on purpose -- it comes from
# settings.half_day_weight, which the operator can change. Everything unknown falls
# to 1.0 AND raises a deviation, so a new portal type is loud rather than silent.
LEAVE_WEIGHTS: dict[str, float] = {
    "leave": 1.0,
    "absent": 1.0,
    "sick": 1.0,
    LATE: 0.0,
}
UNKNOWN_WEIGHT = 1.0


def leave_weight(leave_type: str, settings: Settings) -> float:
    """Days deducted by one leave record. The single source for every caller."""
    key = (leave_type or "").strip().lower()
    if key == HALF_DAY:
        return settings.half_day_weight
    return LEAVE_WEIGHTS.get(key, UNKNOWN_WEIGHT)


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
        weight = leave_weight(key, settings)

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


def late_instances(
    leaves: Iterable[LeaveRecord],
    window: Sequence[date],
    alias_map: Mapping[str, str],
) -> dict[str, int]:
    """Per canonical user, how many DAYS in the window carry a LateIn/EarlyOut.

    Counted separately from `absence_by_user` rather than read back off it, because
    that function keeps one absence per day at the largest weight -- so xavier, who was
    on a half day AND late on 2026-08-24, ends up labelled HALF DAY and his late
    would vanish. They are two different facts about one day and both are recorded.

    DAYS, not records: tremont has two LateIn rows for 2026-08-24 (IDs 940 and 993)
    and that is one late day, not two. Same rule the absence side already uses.
    """
    per_user: dict[str, set[date]] = {}
    for record in leaves:
        if (record.leave_type or "").strip().lower() != LATE:
            continue
        if record.to_date < record.from_date:
            continue
        user = alias_map.get((record.user or "").strip().lower())
        if user is None:
            continue
        for day in window:
            # No Sunday check and no window check here, deliberately: `window`
            # IS the Mon-Sat window, so neither can fire. A guard that cannot
            # fire reads like a rule being enforced when nothing is enforcing
            # it -- and a test written against it passes whether it is there or
            # not, which is exactly what happened to the first version of this.
            if record.from_date <= day <= record.to_date:
                per_user.setdefault(user, set()).add(day)
    return {user: len(days) for user, days in per_user.items()}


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
    notes = {
        "leave": "a whole working day",
        "absent": "a whole working day",
        "sick": "a whole working day",
        HALF_DAY: "from the Half-day weight setting above",
        LATE: "being late does not excuse the day - the expectation stands, and the "
              "shortfall shows in Difference instead. Counted in its own column.",
    }
    rows: list[tuple[str, str, float, str]] = []
    for key, label in LEAVE_LABELS.items():
        rows.append((key.title() if key != LATE else "LateIn/EarlyOut",
                     label, leave_weight(key, settings),
                     notes.get(key, "a whole working day")))
    rows.append(("anything else", "ON LEAVE", UNKNOWN_WEIGHT,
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
