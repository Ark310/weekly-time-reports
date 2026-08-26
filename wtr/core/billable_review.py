"""Find internal hours that look like unbilled client work.

The case for this module, measured on a real week (2026-08-17..22) against a
42,038-row time ledger and a 60,239-row ticket export:

* "Contoso" is by far the largest client in the ledger -- 25,195 hours YTD at
  **20.0% billable**, where every real client runs 37-79%.
* In that one week, 562.4 of 636.5 Contoso hours were non-billable.
* Of those, **251.9 hours sat on tickets whose status is Closed**, 168.4 hours on
  tickets not updated in over 90 days, and 6.9 hours on tickets that belong to a
  **paying client organisation** rather than to Contoso.

None of that proves anyone did anything wrong: internal work is real, and a closed
ticket can legitimately receive a late correction. Every flag here is a prompt to
look, never a conclusion -- which is why each one carries the hours and the ticket
so it can be checked in a few seconds.

Pure by design: no I/O, no Qt, stdlib only, so `tests/test_core_purity.py` keeps it
that way. It takes raw export dicts because the ticket id, client and BILLABLE flag
live there and not on `LedgerRow`.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Mapping, Sequence

# The client name the portal uses for internal work. Compared case-insensitively
# and stripped, because the ticket export spells it "Contoso " with a trailing
# space while the time ledger spells it "Contoso" -- an exact match silently finds
# nothing, which would make this whole module quietly report "all clear".
INTERNAL_CLIENT = "Contoso"

LARGE_ENTRY_HOURS = 2.5         # a single entry above this is worth a look
CONCENTRATION_SHARE = 0.5       # of the person's TOTAL hours, on one internal ticket
STALE_DAYS = 90                 # no ticket activity for this long

CLOSED_STATUSES = frozenset({"closed"})


@dataclass(frozen=True)
class TicketFacts:
    """What the All Tickets Report tells us about one ticket."""

    ticket: str
    organization: str = ""
    status: str = ""
    status_group: str = ""
    days_since_reported: int | None = None
    days_since_update: int | None = None

    @property
    def is_closed(self) -> bool:
        return self.status.strip().lower() in CLOSED_STATUSES

    @property
    def is_internal(self) -> bool:
        return self.organization.strip().lower() == INTERNAL_CLIENT.lower()


@dataclass(frozen=True)
class Flag:
    """One thing worth checking, with the numbers needed to check it."""

    kind: str
    user: str
    ticket: str
    hours: float
    detail: str


def ticket_facts(records: Iterable[Mapping[str, object]]) -> dict[str, TicketFacts]:
    """Index the All Tickets Report by ticket id.

    Column names come from the report as the portal spells them, including the
    spaces: "status group", "days since update".
    """
    out: dict[str, TicketFacts] = {}
    for record in records:
        ticket = str(record.get("id") or "").strip()
        if not ticket:
            continue
        out[ticket] = TicketFacts(
            ticket=ticket,
            organization=str(record.get("organization") or "").strip(),
            status=str(record.get("status") or "").strip(),
            status_group=str(record.get("status group") or "").strip(),
            days_since_reported=_as_int(record.get("days since reported")),
            days_since_update=_as_int(record.get("days since update")),
        )
    return out


def review(
    records: Sequence[Mapping[str, object]],
    tickets: Mapping[str, TicketFacts],
    window: Sequence[date],
    *,
    users: Iterable[str] | None = None,
    large_entry_hours: float = LARGE_ENTRY_HOURS,
    concentration_share: float = CONCENTRATION_SHARE,
    stale_days: int = STALE_DAYS,
) -> list[Flag]:
    """Flag internal, non-billable hours that may be unbilled client work.

    `records` are raw ledger export rows; `window` the Mon-Sat dates of the report.
    `users` restricts the review to the people in the report, so it never comments
    on somebody who is not in it.

    Flags are returned worst-first by hours, so the biggest opportunity reads first.
    """
    wanted = {u.lower() for u in users} if users is not None else None
    days = set(window)

    in_window = []
    for record in records:
        day = _as_date(record.get("TASK_DATE"))
        if day is None or day not in days:
            continue
        user = str(record.get("UserName") or "").strip()
        if not user or (wanted is not None and user.lower() not in wanted):
            continue
        in_window.append((user, record))

    # Denominator for concentration: EVERY hour the person logged this week, across
    # all clients. "Majority of their time" has to mean their whole week, otherwise
    # somebody with a single two-hour internal entry and nothing else reads as 100%.
    total_hours: dict[str, float] = defaultdict(float)
    for user, record in in_window:
        total_hours[user] += _hours(record)

    internal = [(u, r) for u, r in in_window if _is_internal_client(r)]
    per_user_ticket: dict[tuple[str, str], float] = defaultdict(float)
    per_user_ticket_unbilled: dict[tuple[str, str], float] = defaultdict(float)

    flags: list[Flag] = []
    for user, record in internal:
        ticket = str(record.get("SupportId") or "").strip()
        hours = _hours(record)
        per_user_ticket[(user, ticket)] += hours
        if _is_billable(record):
            continue
        per_user_ticket_unbilled[(user, ticket)] += hours

        facts = tickets.get(ticket)
        if hours > large_entry_hours:
            flags.append(Flag(
                "large_entry", user, ticket, hours,
                f"a single non-billable entry of {hours:.2f} h on an internal "
                f"ticket ({_describe(record)})"))
        if facts is not None and facts.is_closed:
            flags.append(Flag(
                "closed_ticket", user, ticket, hours,
                f"{hours:.2f} h logged non-billable against a ticket whose status "
                f"is {facts.status!r}"))
        if (facts is not None and facts.days_since_update is not None
                and facts.days_since_update > stale_days):
            flags.append(Flag(
                "stale_ticket", user, ticket, hours,
                f"{hours:.2f} h logged non-billable against a ticket last updated "
                f"{facts.days_since_update} days ago"))
        if facts is not None and facts.organization and not facts.is_internal:
            # The strongest signal available: the ticket belongs to a paying client,
            # yet the time was booked to internal work and marked non-billable.
            flags.append(Flag(
                "client_owned_ticket", user, ticket, hours,
                f"{hours:.2f} h booked to internal work, but this ticket belongs "
                f"to {facts.organization}"))

    for (user, ticket), hours in per_user_ticket.items():
        total = total_hours.get(user, 0.0)
        if total <= 0:
            continue
        share = hours / total
        unbilled = per_user_ticket_unbilled.get((user, ticket), 0.0)
        # Only when some of it went unbilled. Somebody assigned to one internal
        # project full time and billing it has missed no opportunity, and flagging
        # them is exactly the noise that trains people to ignore this list.
        if share > concentration_share and unbilled > 0:
            flags.append(Flag(
                "single_ticket_concentration", user, ticket, hours,
                f"{share * 100:.0f}% of this person's {total:.2f} h week went to "
                f"one internal ticket ({hours:.2f} h, of which {unbilled:.2f} h "
                f"non-billable)"))

    return sorted(flags, key=_ordering)


def summarise(flags: Sequence[Flag]) -> list[tuple[str, int, float]]:
    """(kind, count, hours) per kind, worst-first by hours.

    Hours are NOT summed across kinds: one entry can trip several flags at once --
    a large entry on a closed ticket owned by a client is three -- so adding the
    kind totals together would overstate the opportunity several times over.
    """
    per_kind: dict[str, list[Flag]] = defaultdict(list)
    for flag in flags:
        per_kind[flag.kind].append(flag)
    rows = [(kind, len(items), sum(f.hours for f in items))
            for kind, items in per_kind.items()]
    return sorted(rows, key=lambda row: -row[2])


def distinct_hours(flags: Sequence[Flag]) -> float:
    """Hours involved, counting each (user, ticket, hours) entry once.

    The honest headline number: `summarise` deliberately double-counts across kinds
    because a reader wants to know how many closed-ticket hours there are AND how
    many large entries, but the total opportunity must not be inflated by it.
    """
    seen: set[tuple[str, str, float, str]] = set()
    total = 0.0
    for flag in flags:
        if flag.kind == "single_ticket_concentration":
            continue        # an aggregate of entries already counted individually
        key = (flag.user, flag.ticket, flag.hours, flag.detail[:0])
        if key in seen:
            continue
        seen.add(key)
        total += flag.hours
    return total


# Sort priority. `client_owned_ticket` leads regardless of size: it is the only
# signal that names a client who could have been billed, and on real data it carries
# the fewest hours (6.92 of 285) -- sorted by hours alone the most actionable rows
# landed near row 300, where nobody scrolls.
_PRIORITY = {
    "client_owned_ticket": 0,
}
_DEFAULT_PRIORITY = 1


def _ordering(flag: "Flag") -> tuple:
    return (_PRIORITY.get(flag.kind, _DEFAULT_PRIORITY), -flag.hours,
            flag.kind, flag.user, flag.ticket)


def _describe(record: Mapping[str, object]) -> str:
    """A short, human hint at what the entry was, for the flag text.

    TimeTask ("Coding", "Research") plus the start of TimeDesc is enough to
    recognise an entry without opening the portal, and short enough not to turn the
    review list into a wall of prose.
    """
    task = str(record.get("TimeTask") or "").strip()
    desc = " ".join(str(record.get("TimeDesc") or "").split())[:48]
    return " - ".join(part for part in (task, desc) if part) or "no description"


def _is_internal_client(record: Mapping[str, object]) -> bool:
    return str(record.get("Client") or "").strip().lower() == INTERNAL_CLIENT.lower()


def _is_billable(record: Mapping[str, object]) -> bool:
    return str(record.get("BILLABLE") or "").strip().upper() == "YES"


def _hours(record: Mapping[str, object]) -> float:
    raw = record.get("DURATION")
    if raw is None:
        return 0.0
    try:
        return float(str(raw).strip())
    except ValueError:
        return 0.0


def _as_int(value: object) -> int | None:
    if value is None or str(value).strip() == "":
        return None
    try:
        return int(float(str(value).strip()))
    except ValueError:
        return None


def _as_date(value: object) -> date | None:
    text = str(value or "").strip()[:10]
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None
