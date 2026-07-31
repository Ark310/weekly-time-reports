"""Build the report model: grid, member rows, rollups, history. Pure stdlib."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, timedelta

from wtr.core.absence import absence_by_user, absent_days
from wtr.core.calendar import (
    holiday_dates, ignored_reason, monday_of, prior_windows, regular_days, week_label,
    week_window,
)
from wtr.core.model import (
    Absence, CalendarEntry, DeptRow, Deviation, LeaveRecord, LedgerRow, MemberRow,
    RosterEntry, Settings, WeeklyReport,
)
from wtr.core.normalize import build_alias_map

SUNDAY = 6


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
    unknown: dict[str, float] = defaultdict(float)
    in_window = set(window)

    for row in rows:
        if row.day not in in_window:
            continue
        user = alias_map.get((row.user or "").strip().lower())
        if user is None:
            unknown[row.user.strip()] += row.duration
            continue
        per_date = grid.setdefault(user, {})
        per_date[row.day] = per_date.get(row.day, 0.0) + row.duration

    deviations = [
        Deviation("unknown_ledger_user", name,
                  f"logged {total:.2f} hours in this window but is not on the roster; "
                  f"not included in any department")
        for name, total in sorted(unknown.items())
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


def _sunday_hours_deviation(total: float, monday: date) -> Deviation | None:
    """The 'sunday_hours' deviation for hours logged on the Sunday immediately
    before `monday`, if any — shared by the current week and every prior
    window so a prior week's Sunday hours cannot go missing without a trace
    the way the current week's already do not."""
    if total <= 0:
        return None
    return Deviation(
        "sunday_hours", f"{monday - timedelta(days=1)}",
        f"{total:.2f} hours logged on the Sunday before this Mon-Sat window; "
        f"excluded from the six day columns by design")


def _calendar_ignored_deviations(
    ignored: Sequence[CalendarEntry], settings: Settings,
) -> list[Deviation]:
    """One deviation per in-window calendar entry that regular_days() excluded
    for an unrecognised entry_type or a location outside holiday_locations —
    naming the entry, its date, its location and why it was excluded."""
    return [
        Deviation(
            "calendar_entry_ignored", entry.name,
            f"{entry.day.isoformat()} ({entry.location!r}, type {entry.entry_type!r}): "
            f"{ignored_reason(entry, settings)}; excluded from Regular Days")
        for entry in ignored
    ]


def member_row(
    username: str,
    department: str,
    hours: Mapping[date, float],
    absences: Mapping[date, Absence],
    regular: float,
    settings: Settings,
) -> MemberRow:
    """Columns H, I, J, K and M for one person.

    Hours and absences coexist: a half day counts 0.5 even when the person logged
    time that day, and the logged number is preserved rather than overwritten by a
    marker. Days Reported is floored at zero, so a full week of leave yields an
    average of N/A instead of a negative divisor.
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
    )


def occurrence_and_average(
    current: float | None,
    history: Sequence[float | None],
    settings: Settings,
) -> tuple[int, float | None]:
    """Columns R and S.

    R counts how many of {M, O, P, Q} are numeric and strictly below the threshold.
    N/A weeks are not counted either way. S is the mean of the numeric values, and is
    populated ONLY when R > 0.
    """
    values = [v for v in (current, *history) if v is not None]
    occurrence = sum(1 for v in values if v < settings.red_threshold)
    average = (sum(values) / len(values)) if (occurrence > 0 and values) else None
    return occurrence, average


def _averages_for_window(
    rows: Iterable[LedgerRow],
    leaves: Iterable[LeaveRecord],
    calendar_entries: Iterable[CalendarEntry],
    window: Sequence[date],
    alias_map: Mapping[str, str],
    usernames: Iterable[str],
    settings: Settings,
) -> tuple[dict[str, float | None], list[Deviation]]:
    """Run one window through the same pipeline and return each person's average.

    Used for the O/P/Q history columns, so a prior week is computed exactly the way
    the current week is — never approximated. Deviations from this window are
    returned too: an unrecognised leave type or an unknown user in a prior week
    changes that week's average exactly as it would this week's, so it cannot be
    dropped here — the caller tags and surfaces it instead.

    Residual, stated honestly: a None result means "no ledger rows and no leave
    records for this person in this window", and that conflates two different
    realities — "not yet employed" and "employed, present, and genuinely logged
    nothing". Both render as N/A and both drop out of occurrence_and_average, so
    someone who logged nothing for three straight prior weeks with no leave shows
    O=P=Q=N/A and R counts only the current week — hiding the exact pattern R
    exists to surface. This module cannot tell the two cases apart from the data
    it has; doing so needs the pull's real coverage dates, which is Phase 2. Do
    not "fix" this by treating a no-evidence week as a numeric zero — that
    reintroduces the new-joiner false positive this design already removed.
    """
    rows = list(rows)
    grid, grid_devs = hours_grid(rows, window, alias_map)
    holidays = holiday_dates(window, calendar_entries, settings)
    absences, leave_devs = absence_by_user(leaves, window, holidays, alias_map, settings)
    reg = regular_days(window, calendar_entries, settings)
    regular = reg.value
    calendar_devs = _calendar_ignored_deviations(reg.ignored, settings)
    sunday_dev = _sunday_hours_deviation(sunday_hours(rows, window[0], alias_map), window[0])

    out: dict[str, float | None] = {}
    for user in usernames:
        user_hours = grid.get(user, {})
        user_absences = absences.get(user, {})
        if not user_hours and not user_absences:
            # No hours AND no leave records: we have no evidence about this person
            # for this week, which is not the same as evidence of zero. Reporting
            # 0.0 here would make occurrence_and_average count it as a sub-threshold
            # week and flag a new joiner for weeks before they were employed.
            # This same branch also fires for someone who WAS employed, present,
            # and genuinely logged nothing that week — we cannot tell the two
            # apart from the data this module has. See this function's docstring.
            out[user] = None
            continue
        row = member_row(user, "", user_hours, user_absences, regular, settings)
        out[user] = row.average
    sunday_devs = [sunday_dev] if sunday_dev is not None else []
    return out, list(grid_devs) + list(leave_devs) + calendar_devs + sunday_devs


def build_report(
    *,
    ledger_rows: Iterable[LedgerRow],
    leaves: Iterable[LeaveRecord],
    calendar_entries: Iterable[CalendarEntry],
    roster: Iterable[RosterEntry],
    monday: date,
    settings: Settings = Settings(),
    selected: Iterable[str] | None = None,
    prior_ledger_rows: Iterable[LedgerRow] | None = None,
) -> WeeklyReport:
    """Assemble the whole WeeklyReport for one Mon-Sat window.

    `selected` limits which roster members appear; rollups then recompute over the
    selection so the sheet always reconciles with itself, while the unfiltered
    company figures are kept in `company_wide`.
    """
    ledger_rows = list(ledger_rows)
    leaves = list(leaves)
    calendar_entries = list(calendar_entries)
    roster = list(roster)
    history_rows = list(prior_ledger_rows) if prior_ledger_rows is not None else ledger_rows

    monday = monday_of(monday)
    window = week_window(monday)
    alias_map = build_alias_map(roster)

    included = [e for e in roster if e.included]
    all_names = [e.username for e in included]
    chosen = set(selected) if selected is not None else set(all_names)
    active = [e for e in included if e.username in chosen]

    grid, grid_devs = hours_grid(ledger_rows, window, alias_map)
    holidays = holiday_dates(window, calendar_entries, settings)
    absences, leave_devs = absence_by_user(leaves, window, holidays, alias_map, settings)
    reg = regular_days(window, calendar_entries, settings)

    # --- member rows, grouped by department
    by_dept: dict[str, list[MemberRow]] = defaultdict(list)
    for entry in active:
        by_dept[entry.department].append(member_row(
            entry.username, entry.department,
            grid.get(entry.username, {}), absences.get(entry.username, {}),
            reg.value, settings,
        ))

    # --- history: three prior windows through the identical pipeline
    windows_before = prior_windows(monday, count=3)
    labels = [week_label(w) for w in windows_before]
    chosen_names = [e.username for e in active]
    per_window: list[dict[str, float | None]] = []
    history_deviations: list[Deviation] = []
    for w, label in zip(windows_before, labels):
        averages, devs = _averages_for_window(history_rows, leaves, calendar_entries, w,
                                              alias_map, chosen_names, settings)
        per_window.append(averages)
        # Tagged by subject, not kind, so deviations stay groupable by type; a
        # current-week anomaly stays untagged since it needs no such context.
        history_deviations.extend(
            Deviation(dev.kind, f"[{label}] {dev.subject}", dev.detail) for dev in devs)

    departments: list[DeptRow] = []
    for name in sorted(by_dept):
        members = sorted(by_dept[name], key=lambda m: m.username.lower())
        for member in members:
            member.history = [w.get(member.username) for w in per_window]
            member.occurrence, member.avg_4wk = occurrence_and_average(
                member.average, member.history, settings)
        day_hours = {
            day: float(sum(m.hours.get(day, 0.0) for m in members))
            for day in window
            if any(day in m.hours for m in members)
        }
        departments.append(DeptRow(
            name=name, hours=day_hours,
            grand_total=float(sum(m.grand_total for m in members)),
            members=members,
        ))

    # --- deviations: current week first, then history windows (most recent first)
    deviations = list(grid_devs) + list(leave_devs) + \
        _calendar_ignored_deviations(reg.ignored, settings)
    sunday_total = sunday_hours(ledger_rows, monday, alias_map)
    current_sunday_dev = _sunday_hours_deviation(sunday_total, monday)
    if current_sunday_dev is not None:
        deviations.append(current_sunday_dev)
    deviations.extend(history_deviations)

    # --- unfiltered company figures, for context on a filtered run
    company_total = float(sum(
        sum(days.values()) for user, days in grid.items()
        if user in set(all_names)
    ))
    company = {"grand_total": company_total, "member_count": float(len(all_names))}

    return WeeklyReport(
        window=window,
        departments=departments,
        settings_used=settings,
        holidays_applied=reg.holidays,
        working_days_applied=reg.working_days,
        deviations=deviations,
        prior_week_labels=labels,
        sunday_hours_excluded=sunday_total,
        company_wide=company,
    )
