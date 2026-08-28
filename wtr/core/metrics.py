"""Build the report model: grid, member rows, rollups, history. Pure stdlib."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta

from wtr.core.absence import absent_days
from wtr.core.model import (
    Absence, Deviation, LedgerRow, MemberRow, Settings,
)

SUNDAY = 6


def billable_split(
    rows: Iterable[LedgerRow],
    window: Sequence[date],
    alias_map: Mapping[str, str],
) -> dict[str, tuple[float, float]]:
    """Per canonical user, (billable, non-billable) hours inside the window.

    Deliberately a separate function rather than an extra return value from
    hours_grid: that function's contract is relied on by the CLI, the replay
    script and ~30 tests, and widening it to carry a split would have been a
    breaking change for a purely additive feature.

    Resolves aliases exactly as hours_grid does, so `Duarte.Patel` and `A.Patel`
    land on one person here too -- otherwise their split would disagree with
    their own Grand Total.
    """
    split: dict[str, tuple[float, float]] = {}
    in_window = set(window)
    for row in rows:
        if row.day not in in_window:
            continue
        user = alias_map.get(row.user.lower())
        if user is None:
            # Unknown users are reported by hours_grid, which sees the same rows.
            # Flagging again here would double every unknown-user deviation.
            continue
        billable, nonbillable = split.get(user, (0.0, 0.0))
        if row.billable:
            split[user] = (billable + row.duration, nonbillable)
        else:
            split[user] = (billable, nonbillable + row.duration)
    return split


def hours_grid(
    rows: Iterable[LedgerRow],
    window: Sequence[date],
    alias_map: Mapping[str, str],
) -> tuple[dict[str, dict[date, float]], list[Deviation]]:
    """Sum DURATION per canonical user per date, restricted to the window.

    Rows outside the window are simply not this week's business, so they are dropped
    quietly. A row whose user is unknown to the roster IS reported — silently
    discarding logged hours is exactly the failure mode this tool exists to prevent.
    """
    grid: dict[str, dict[date, float]] = {}
    # Keyed on the CASEFOLDED name, with the first spelling seen kept for the
    # message. Resolution lowercases, so keying the tally on the raw spelling
    # reported "Nolan" and "nolan" as two unrostered people who are one -- twice the
    # deviations to chase, and each showing only part of the hours at stake.
    unknown: dict[str, float] = defaultdict(float)
    unknown_spelling: dict[str, str] = {}
    in_window = set(window)

    for row in rows:
        if row.day not in in_window:
            continue
        raw = (row.user or "").strip()
        user = alias_map.get(raw.lower())
        if user is None:
            unknown[raw.lower()] += row.duration
            unknown_spelling.setdefault(raw.lower(), raw)
            continue
        per_date = grid.setdefault(user, {})
        per_date[row.day] = per_date.get(row.day, 0.0) + row.duration

    deviations = [
        Deviation("unknown_ledger_user", unknown_spelling[key],
                  f"logged {total:.2f} hours in this window but is not on the roster; "
                  f"not included in any department")
        for key, total in sorted(unknown.items())
    ]
    return grid, deviations


def sunday_hours(
    rows: Iterable[LedgerRow], monday: date, alias_map: Mapping[str, str],
) -> float:
    """Hours logged on the Sunday immediately before the window.

    The report is Mon-Sat by design, but the number is surfaced on the Validation
    sheet so it is never lost without a trace.
    """
    sunday = monday - timedelta(days=1)
    return float(sum(
        r.duration for r in rows
        if r.day == sunday and alias_map.get((r.user or "").strip().lower()) is not None
    ))


def member_row(
    username: str,
    department: str,
    hours: Mapping[date, float],
    absences: Mapping[date, Absence],
    regular: float,
    settings: Settings,
) -> MemberRow:
    """Columns H, I, J, K, L and O for one person.

    Hours and absences coexist: a half day counts 0.5 even when the person logged
    time that day, and the logged number is preserved rather than overwritten by a
    marker. Expected Work Days is floored at zero, so a full week of leave yields an
    average of N/A instead of a negative divisor -- and, with it, expected hours of
    zero rather than a negative target nobody could ever meet.
    """
    total = float(sum(hours.values()))
    absent = absent_days(absences)
    reported = max(regular - absent, 0.0)
    average = (total / reported) if reported > 0 else None
    return MemberRow(
        username=username,
        department=department,
        hours=dict(hours),
        markers={day: a.label for day, a in absences.items()},
        grand_total=total,
        regular_days=regular,
        absent_days=absent,
        days_reported=reported,
        average=average,
        # Computed here, at the one place that already holds both the floored day
        # count and the settings, so the workbook formula (=K*7), the PDF and the
        # app cannot each arrive at their own answer.
        expected_hours=reported * settings.standard_hours,
    )


def occurrence_and_average(
    current: float | None,
    history: Sequence[float | None],
    settings: Settings,
) -> tuple[int, float | None]:
    """Columns R and S.

    Counts how many of the four weekly averages are numeric and strictly below a
    STANDARD DAY -- `standard_hours`, not `red_threshold`. "Non compliant" means the
    week did not reach a full day's average; `red_threshold` is the lower, redder
    edge that separates a real shortfall from a near miss within that. Keying this
    off the red edge would stop counting the amber weeks, which are exactly the ones
    a four-week pattern is meant to surface.

    N/A weeks are not counted either way. The average is the mean of the numeric
    values, and is populated ONLY when the count is above zero.
    """
    values = [v for v in (current, *history) if v is not None]
    occurrence = sum(1 for v in values if v < settings.standard_hours)
    average = (sum(values) / len(values)) if (occurrence > 0 and values) else None
    return occurrence, average


