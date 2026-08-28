"""Every dataclass the engine uses. Pure stdlib — see tests/test_core_purity.py."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class Settings:
    """Tunable rules. Whatever produced a sheet is stamped into its Validation tab."""

    regular_days_baseline: float = 4.86
    standard_hours: float = 7.0
    half_day_weight: float = 0.5
    # The RED/amber edge, not the clean bar. Below this is a red flag; from here up
    # to standard_hours is amber; standard_hours and above is clean. Defaulting it
    # to 7.0 -- the same as standard_hours -- would collapse the amber band to
    # nothing, which is what happened before these two were recognised as the two
    # edges they are. The operator's own configuration is 6.90 / 7.00.
    red_threshold: float = 6.9
    holiday_locations: frozenset[str] = frozenset({"Offshore", "Karachi"})


# --------------------------------------------------------------------------- inputs

@dataclass(frozen=True)
class LedgerRow:
    """One time entry. `day` is already parsed from the portal's raw ISO string."""

    user: str
    day: date
    duration: float
    # From the export's BILLABLE column (YES/NO). Defaults False so the ~40
    # existing constructions in tests keep working, and because guessing True
    # would inflate a billing figure -- the conservative default is the safe one.
    # DONOT_BILL is NOT used: it is empty on all 38,659 rows of a real export.
    billable: bool = False


@dataclass(frozen=True)
class LeaveRecord:
    """A User Holidays row. There is no status field on the portal — every record counts."""

    user: str
    leave_type: str          # "Leave" | "Half Day" | "Sick"
    from_date: date
    to_date: date            # inclusive


@dataclass(frozen=True)
class CalendarEntry:
    """A Holidays & Overtime row."""

    name: str
    entry_type: str          # "Holiday" | "Working Day"
    day: date
    location: str            # "Offshore" | "Onshore" | "Karachi"


@dataclass(frozen=True)
class RosterEntry:
    username: str
    display_name: str
    department: str
    aliases: tuple[str, ...] = ()
    included: bool = True


@dataclass(frozen=True)
class Absence:
    """One resolved absence on one date."""

    weight: float            # 1.0 full day, 0.5 half day
    label: str               # "ON LEAVE" | "HALF DAY" | "SICK"


@dataclass(frozen=True)
class Deviation:
    """Anything the operator must see. Never swallow one of these."""

    kind: str                # e.g. "unknown_user", "bad_duration", "sunday_hours"
    subject: str
    detail: str


# --------------------------------------------------------------------------- output

@dataclass
class MemberRow:
    username: str
    department: str
    hours: dict[date, float]              # only dates with logged hours
    markers: dict[date, str]              # date -> "ON LEAVE" | "HALF DAY" | "SICK"
    grand_total: float                    # column H  Grand Total
    regular_days: float                   # column I  Total Work days this week
    absent_days: float                    # column J  Approved Absent days
    days_reported: float                  # column K  Expected Work Days
    average: float | None                 # column O; None renders as "N/A"
    expected_hours: float = 0.0           # column L  = K * standard_hours
    history: list[float | None] = field(default_factory=list)   # columns Q, R, S
    occurrence: int = 0                                          # column T
    avg_4wk: float | None = None                                 # column U
    # Set by assemble.py from billable_split. Declared here with a default rather
    # than attached dynamically, which is what happened before: a MemberRow built
    # anywhere but assemble() had no such attribute at all, so DeptRow.billable_hours
    # raised AttributeError instead of reading zero.
    billable_hours: float = 0.0           # column W
    nonbillable_hours: float = 0.0        # column X
    # Column Y. Days this week carrying a LateIn/EarlyOut, which deducts nothing
    # from J -- the count IS the record of it, which is why it needs its own column
    # rather than being inferred from the absence markers.
    late_count: int = 0

    @property
    def is_reporting(self) -> bool:
        """True when this member has a numeric average.

        This is exactly the predicate TeamCount uses, and it reproduces the legacy
        divisors: SQA's 14 is 15 members minus slena, whose average is N/A.
        """
        return self.average is not None

    @property
    def actual_hours(self) -> float:
        """Column M. Identical to the Grand Total by construction.

        Both are the sum of the six day columns, and the sheet carries both on
        purpose: H comes down the pivot from the hours grid, M re-adds B:G live in
        the cell. They agree, and a week where they ever stop agreeing is worth
        seeing rather than reconciling by hand.
        """
        return self.grand_total

    @property
    def difference(self) -> float:
        """Column N = (Expected - Actual) x -1, i.e. hours over/under expectation.

        Signed so that POSITIVE is good: someone who put in more than expected
        reads +2.40 and is not flagged, and only a shortfall goes negative and red.
        The plain subtraction would have put the better outcome in the red.
        """
        return self.actual_hours - self.expected_hours


@dataclass
class DeptRow:
    name: str
    hours: dict[date, float]
    grand_total: float
    members: list[MemberRow]

    @property
    def team_count(self) -> int:
        return sum(1 for m in self.members if m.is_reporting)

    @property
    def average_sum(self) -> float:
        """Sum of members' numeric averages — a sum of averages, matching legacy."""
        return sum(m.average for m in self.members if m.average is not None)

    @property
    def per_head_average(self) -> float | None:
        return self.average_sum / self.team_count if self.team_count else None

    @property
    def billable_hours(self) -> float:
        """Derived from members rather than stored, so the split cannot drift out
        of agreement with the Grand Total the team already trusts."""
        return sum(m.billable_hours for m in self.members)

    @property
    def nonbillable_hours(self) -> float:
        return sum(m.nonbillable_hours for m in self.members)

    @property
    def actual_hours(self) -> float:
        """Column M on the department row: the team's own members, and only those.

        This exists because of a mistake worth encoding against. In the hand-built
        sheet, Business Services' M total sat on the CSQA row below it while the
        Business Services row had no M at all -- the range was right, the row was
        wrong, and it read as CSQA having logged another team's hours. Deriving the
        figure from `self.members` makes the total and the row it prints on the same
        fact, so they cannot come apart again.
        """
        return sum(m.actual_hours for m in self.members)

    @property
    def expected_hours(self) -> float:
        return sum(m.expected_hours for m in self.members)

    @property
    def late_count(self) -> int:
        return sum(m.late_count for m in self.members)


@dataclass
class WeeklyReport:
    window: list[date]                    # six dates, Mon..Sat
    departments: list[DeptRow]
    settings_used: Settings | None
    holidays_applied: list[CalendarEntry] = field(default_factory=list)
    working_days_applied: list[CalendarEntry] = field(default_factory=list)
    deviations: list[Deviation] = field(default_factory=list)
    prior_week_labels: list[str] = field(default_factory=list)
    sunday_hours_excluded: float = 0.0
    company_wide: dict[str, float] = field(default_factory=dict)

    @property
    def members(self) -> list[MemberRow]:
        return [m for d in self.departments for m in d.members]

    @property
    def grand_total(self) -> float:
        return sum(d.grand_total for d in self.departments)

    @property
    def billable_total(self) -> float:
        """Billable hours across the members on this report -- i.e. the people
        selected, not the whole company."""
        return sum(m.billable_hours for m in self.members)

    @property
    def nonbillable_total(self) -> float:
        return sum(m.nonbillable_hours for m in self.members)

    @property
    def expected_total(self) -> float:
        return sum(m.expected_hours for m in self.members)

    @property
    def difference_total(self) -> float:
        """Company-wide hours over/under expectation, same sign convention as N."""
        return self.grand_total - self.expected_total

    @property
    def late_total(self) -> int:
        return sum(m.late_count for m in self.members)
