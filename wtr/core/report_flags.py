"""Why each highlighted cell on the General Report is highlighted. Pure stdlib.

The sheet colours cells; it cannot say why, and a colour with no stated rule is a
prompt nobody can act on. Anyone reading a red row has to reconstruct the reason
from the numbers beside it -- and on a real week the reason was usually *not* what
it looked like: of five apparent shortfalls, four were hours entered on the Friday
after the report ran.

So the conditions are derived here, once, from the same thresholds the workbook's
conditional formatting uses. The Flags sheet renders these rows; it does not decide
them. A rule that changed in `brand.py` but not here would put a colour on the grid
that the Flags sheet denied, which is worse than having no Flags sheet.

Named `ReportFlag` rather than `Flag` because `wtr.core.billable_review.Flag`
already exists and means something quite different -- an internal time entry that
may be unbilled client work. Two things called Flag in one report is a confusion
waiting to happen.
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from wtr.core.model import MemberRow, Settings, WeeklyReport

# Kinds, in the order they are worth reading: the strongest signal first.
AVERAGE_BELOW = "average_below"
AVERAGE_NEAR_MISS = "average_near_miss"
DIFFERENCE_SHORT = "difference_short"
REPEAT_NON_COMPLIANCE = "repeat_non_compliance"
PRIOR_WEEK_BELOW = "prior_week_below"

KIND_ORDER = (REPEAT_NON_COMPLIANCE, AVERAGE_BELOW, DIFFERENCE_SHORT,
              AVERAGE_NEAR_MISS, PRIOR_WEEK_BELOW)

KIND_NAMES = {
    AVERAGE_BELOW: "Average below the threshold",
    AVERAGE_NEAR_MISS: "Average just below the threshold",
    DIFFERENCE_SHORT: "Fewer hours than expected",
    REPEAT_NON_COMPLIANCE: "Non-compliant in several of the past 4 weeks",
    PRIOR_WEEK_BELOW: "A prior week below the threshold",
}

# The two tier edges come from the two settings that already exist:
#   red_threshold   the red/amber boundary -- below it is a real shortfall
#   standard_hours  the amber/clean boundary -- the standard working day
#
# There is deliberately no third constant. An earlier version derived the red edge
# as `red_threshold - 0.1`, which meant the operator's own 6.90 setting produced a
# red edge of 6.80 -- a number that appears in no setting and that nobody chose.
# The escalation bands on the non-compliance count, matching the workbook's
# amber_rule(1) / strong_red_rule(2) on column T.
AMBER_WEEKS = 1
RED_WEEKS = 2


@dataclass(frozen=True)
class ReportFlag:
    """One highlighted cell, and the reason for it."""

    kind: str
    user: str
    department: str
    column: str          # the workbook column letter the highlight sits in
    value: float         # the figure that tripped the rule
    detail: str
    severity: str        # "red" | "amber"

    @property
    def name(self) -> str:
        return KIND_NAMES.get(self.kind, self.kind)


def _fmt(value: float) -> str:
    return f"{value:,.2f}"


def flags_for_member(member: MemberRow, settings: Settings,
                     prior_labels: Sequence[str] = ()) -> list[ReportFlag]:
    """Every highlight on one member's row, strongest first."""
    red_below = settings.red_threshold
    clean_from = settings.standard_hours
    found: list[ReportFlag] = []

    def add(kind: str, column: str, value: float, detail: str, severity: str) -> None:
        found.append(ReportFlag(kind, member.username, member.department,
                                column, value, detail, severity))

    if member.occurrence > RED_WEEKS:
        add(REPEAT_NON_COMPLIANCE, "T", float(member.occurrence),
            f"below {_fmt(clean_from)} in {member.occurrence} of the past 4 weeks",
            "red")
    elif member.occurrence > AMBER_WEEKS:
        add(REPEAT_NON_COMPLIANCE, "T", float(member.occurrence),
            f"below {_fmt(clean_from)} in {member.occurrence} of the past 4 weeks",
            "amber")

    average = member.average
    if average is not None:
        if average < red_below:
            add(AVERAGE_BELOW, "O", average,
                f"{_fmt(average)} h/day, below the {_fmt(red_below)} red-flag "
                f"threshold, over {_fmt(member.days_reported)} expected work day(s)",
                "red")
        elif average < clean_from:
            add(AVERAGE_NEAR_MISS, "O", average,
                f"{_fmt(average)} h/day - at or above the {_fmt(red_below)} red-flag "
                f"threshold but short of the {_fmt(clean_from)} standard day", "amber")

    if member.difference < 0:
        add(DIFFERENCE_SHORT, "N", member.difference,
            f"{_fmt(member.actual_hours)} h logged against {_fmt(member.expected_hours)} "
            f"h expected, {_fmt(-member.difference)} h short", "red")

    for index, value in enumerate(member.history[:3]):
        if value is None or value >= clean_from:
            continue
        label = prior_labels[index] if index < len(prior_labels) else f"week -{index + 1}"
        # Red, because the grid paints Q:S red -- red_rule(threshold), the same
        # rule the average uses. It is tempting to call a prior week "amber" as
        # mere context, but this sheet describes the grid, and a row here naming a
        # colour the cell does not have is the one thing it must never do.
        add(PRIOR_WEEK_BELOW, "QRS"[index], value,
            f"{_fmt(value)} h/day in {label}", "red")

    return sorted(found, key=lambda f: KIND_ORDER.index(f.kind))


def flags_for_report(report: WeeklyReport) -> list[ReportFlag]:
    """Every highlight on the sheet, grouped by member in the sheet's own order.

    Sheet order, not severity order: somebody cross-checking a red row against
    this list is reading down the grid, and a list sorted by severity would make
    them hunt. Within one member the strongest signal comes first.
    """
    settings = report.settings_used or Settings()
    out: list[ReportFlag] = []
    for dept in report.departments:
        for member in dept.members:
            out.extend(flags_for_member(member, settings, report.prior_week_labels))
    return out


def summarise(flags: Iterable[ReportFlag]) -> list[tuple[str, int]]:
    """(kind, count) in KIND_ORDER, skipping kinds that did not occur.

    The counts deliberately overlap: one member below 6.90 is counted under the
    average AND under the difference, because both cells really are highlighted.
    The total is therefore a count of HIGHLIGHTS, never of people -- reading it as
    a headcount would overstate the problem, which is the opposite of useful.
    """
    counted: dict[str, int] = {}
    for flag in flags:
        counted[flag.kind] = counted.get(flag.kind, 0) + 1
    return [(kind, counted[kind]) for kind in KIND_ORDER if kind in counted]


def flagged_members(flags: Iterable[ReportFlag]) -> list[str]:
    """Distinct usernames with at least one highlight, first-seen order."""
    seen: dict[str, None] = {}
    for flag in flags:
        seen.setdefault(flag.user, None)
    return list(seen)
