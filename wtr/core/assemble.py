"""Assemble a WeeklyReport from the per-member math in metrics.py.

Split out of metrics.py, which held both per-member arithmetic and report
assembly, because the two halves have different futures.

NOT YET DELIVERED: threading the pull's real coverage dates through here, so
a history window with no data can be told apart from one the pull never
covered. Phase 2 did not do it. That gap is related to a real defect Phase 2
shipped and fixed late -- needs_last_year compared the target week against
its own year rather than the year the portal's YTD export covers -- so a
window outside the pull produced an all-zero report with no deviation.
Coverage dates would have made that visible from the data alone.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import date, timedelta

from wtr.core.absence import absence_by_user, late_instances
from wtr.core.calendar import (
    holiday_dates, ignored_reason, monday_of, prior_windows, regular_days,
    week_label, week_window,
)
from wtr.core.metrics import (
    billable_split, hours_grid, member_row, occurrence_and_average,
    sunday_hours,
)
from wtr.core.model import (
    CalendarEntry, DeptRow, Deviation, LeaveRecord, LedgerRow, MemberRow,
    RosterEntry, Settings, WeeklyReport,
)
from wtr.core.normalize import build_alias_map

# The O/P/Q history block is three prior weeks. Declared once: this count was
# hardcoded in three places (the progress total, the prior_windows call, and the
# progress label), all of which had to move in lockstep by hand with nothing to
# catch a miss.
HISTORY_WINDOW_COUNT = 3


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
    it has; doing so needs the pull's real coverage dates, still not delivered. Do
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


def _excluded_with_hours_deviations(
    roster: Iterable[RosterEntry], grid: Mapping[str, Mapping[date, float]],
) -> list[Deviation]:
    """Flag roster members marked `included=False` who logged hours this window.

    Their hours are deliberately absent from every department, the Grand Total
    and the company-wide figure — but silence about it is the danger. A joiner
    discovered by `merge_portal_users` is stored `included=False`, so the
    `roster_department_unknown` deviation fires on the FIRST run only; from the
    second run onward they match by username and nothing flags them again. Their
    hours then vanish with no trace, and a new joiner is exactly the person this
    report is most likely to be assessing.

    `build_alias_map` covers the whole roster, so their rows resolve cleanly and
    never raise `unknown_ledger_user` either. This is the only signal.
    """
    out: list[Deviation] = []
    for entry in roster:
        if entry.included:
            continue
        hours = sum((grid.get(entry.username) or {}).values())
        if hours > 0:
            out.append(Deviation(
                "excluded_member_logged_hours", entry.username,
                f"is on the roster with included=False but logged {hours:.2f} "
                f"hour(s) in this window; excluded from every department, the "
                f"Grand Total and the company-wide figure. Set a department and "
                f"include them, or confirm the exclusion is intended."))
    return out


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
    progress: Callable[[str, int, int], None] | None = None,
) -> WeeklyReport:
    """Assemble the whole WeeklyReport for one Mon-Sat window.

    `selected` limits which roster members appear; rollups then recompute over the
    selection so the sheet always reconciles with itself, while the unfiltered
    company figures are kept in `company_wide`.

    `progress`, if given, is called as `progress(step_label, done, total)` once
    before each of the four window computations (the current week, then the
    three history windows) and once more at completion -- five calls in total,
    `done` counting 0..`total` so a GUI on a worker thread has something better
    to show than a frozen window across a ~36,000-row run. A callback that
    raises is left to propagate: this function has nothing mutable to leave
    half-built, and swallowing the exception would hide a real bug in the
    caller's own callback.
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

    total_windows = 1 + HISTORY_WINDOW_COUNT      # the current week plus history

    def notify(label: str, done: int) -> None:
        if progress is not None:
            progress(label, done, total_windows)

    notify("current week", 0)
    grid, grid_devs = hours_grid(ledger_rows, window, alias_map)
    grid_devs.extend(_excluded_with_hours_deviations(roster, grid))
    split = billable_split(ledger_rows, window, alias_map)
    holidays = holiday_dates(window, calendar_entries, settings)
    absences, leave_devs = absence_by_user(leaves, window, holidays, alias_map, settings)
    # Counted separately from `absences`, which keeps one entry per day at the
    # largest weight -- a half day and a late on one date would otherwise lose the
    # late entirely. See absence.late_instances.
    lates = late_instances(leaves, window, alias_map)
    reg = regular_days(window, calendar_entries, settings)

    # --- member rows, grouped by department
    by_dept: dict[str, list[MemberRow]] = defaultdict(list)
    for entry in active:
        member = member_row(
            entry.username, entry.department,
            grid.get(entry.username, {}), absences.get(entry.username, {}),
            reg.value, settings,
        )
        # Attach the billable split. DeptRow and WeeklyReport derive their
        # totals from these, so the split reconciles with the Grand Total by
        # construction rather than by a second summation that could drift.
        billable, nonbillable = split.get(entry.username, (0.0, 0.0))
        member.billable_hours = billable
        member.nonbillable_hours = nonbillable
        member.late_count = lates.get(entry.username, 0)
        by_dept[entry.department].append(member)

    # --- history: three prior windows through the identical pipeline
    windows_before = prior_windows(monday, count=HISTORY_WINDOW_COUNT)
    labels = [week_label(w) for w in windows_before]
    chosen_names = [e.username for e in active]
    per_window: list[dict[str, float | None]] = []
    history_deviations: list[Deviation] = []
    for idx, (w, label) in enumerate(zip(windows_before, labels), start=1):
        notify(f"history window {idx} of {len(windows_before)}", idx)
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

    notify("report complete", total_windows)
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
