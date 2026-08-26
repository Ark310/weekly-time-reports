"""Find internal hours that look like unbilled client work.

The case for this module, measured on a real week (2026-08-17..22) against a
42,038-row time ledger and a 60,239-row ticket export:

* "Contoso" is by far the largest client in the ledger -- 25,195 hours YTD at
  **20.0% billable**, where every real client runs 37-79%.
* In that one week, 562.4 of 636.5 Contoso hours were non-billable.

The rules below were **narrowed after reviewing what they actually flagged**, which
is the part worth remembering. The first version produced 349 flags, and six of them
-- every single client-owned flag -- were false positives: 0.43 to 1.67 hours of
knowledge transfer, internal scoping, config work and reading documentation, each
sitting beside correctly billed client entries on the same ticket. That is ordinary
practice, not a missed opportunity, and a signal that is always wrong teaches people
to ignore the whole list. Likewise, 25 entries (37.04 h) had been flagged for sitting
on a closed ticket when the time was logged while it was still open.

So: a client-owned ticket needs a single entry over 3 h; a closed ticket only counts
when the time was logged AFTER its last update; and a person whose week went more to
internal work than to clients is flagged as a person, with their tickets as the
evidence -- because an aggregate of six small entries is invisible to any per-entry
rule, which is exactly how one was misread as a single 7-hour entry.

None of this proves anyone did anything wrong. Every flag is a prompt to look, never
a conclusion, which is why each carries the hours and the ticket so it can be settled
in seconds.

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

# A small internal entry on a client's ticket is ordinary working practice, not a
# missed opportunity. Reviewed on real data, all six client-owned flags in one week
# were 0.43-1.67h of exactly that: knowledge transfer ("addressing knowledge gap to
# dallas"), internal scoping, config work, reading documentation -- each sitting
# beside correctly billed client entries on the same ticket. Six flags, six false
# positives. Only a substantial single entry is worth surfacing.
CLIENT_OWNED_MIN_HOURS = 3.0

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
    # The report carries no "closed on" column. `last updated on` is the nearest
    # thing, and it is what decides whether time was logged after closure. It errs
    # toward FEWER flags: a later administrative edit moves the cutoff forward, so
    # some genuinely-after time reads as before rather than the other way round.
    last_updated: date | None = None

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
    # The ledger's own row id, unique per time entry (verified: 42,038 distinct ids
    # across 42,038 rows). It is what lets two signals about the SAME entry merge
    # into one row without merging two different entries that happen to share a
    # person, a ticket and a duration -- which really happens, and would silently
    # drop real work.
    entry_id: str = ""


@dataclass(frozen=True)
class MergedFlag:
    """One row: a single entry, or one person-and-ticket, with every reason it
    tripped.

    Separate from `Flag` rather than a Flag with a joined kind string, so nothing
    downstream has to parse a label back apart to know which signals fired.
    """

    kinds: tuple[str, ...]
    user: str
    ticket: str
    hours: float
    details: tuple[str, ...]
    entry_id: str = ""

    @property
    def kind(self) -> str:
        """The leading signal, for anything that wants a single label."""
        return self.kinds[0]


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
            last_updated=_as_date(record.get("last updated on")),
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
    client_owned_min_hours: float = CLIENT_OWNED_MIN_HOURS,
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
    internal_hours: dict[str, float] = defaultdict(float)
    for user, record in internal:
        internal_hours[user] += _hours(record)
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
        day = _as_date(record.get("TASK_DATE"))
        entry_id = str(record.get("ID") or "").strip()

        facts = tickets.get(ticket)
        if hours > large_entry_hours:
            flags.append(Flag(
                "large_entry", user, ticket, hours,
                f"a single non-billable entry of {hours:.2f} h on an internal "
                f"ticket ({_describe(record)})", entry_id))
        # Only time logged AFTER the ticket was closed. Hours entered while it was
        # still open are ordinary work that happened to be closed afterwards, and
        # flagging them buried the real cases: on one measured week that rule alone
        # separated 25 legitimate entries (37.04 h) from 156 (214.90 h) that landed
        # after the ticket's last update.
        if (facts is not None and facts.is_closed and day is not None
                and facts.last_updated is not None and day > facts.last_updated):
            flags.append(Flag(
                "closed_ticket", user, ticket, hours,
                f"{hours:.2f} h logged on {day} against a ticket marked "
                f"{facts.status!r}, whose last update was "
                f"{facts.last_updated}", entry_id))
        if (facts is not None and facts.days_since_update is not None
                and facts.days_since_update > stale_days):
            flags.append(Flag(
                "stale_ticket", user, ticket, hours,
                f"{hours:.2f} h logged non-billable against a ticket last updated "
                f"{facts.days_since_update} days ago", entry_id))
        if (facts is not None and facts.organization and not facts.is_internal
                and hours > client_owned_min_hours):
            flags.append(Flag(
                "client_owned_ticket", user, ticket, hours,
                f"a single {hours:.2f} h entry booked to internal work, on a "
                f"ticket belonging to {facts.organization}", entry_id))

    # Whose week went more to internal work than to clients. The unit here is the
    # PERSON, with their internal tickets as the evidence -- which is what an
    # aggregate of small entries actually looks like. Measured: moretti logged
    # 8.09 h across six entries on one internal ticket, which no per-entry rule
    # could see, while his week was still 32.58 h client against 9.76 h internal --
    # so he is correctly NOT flagged here.
    for user, internal_total in sorted(internal_hours.items()):
        client_total = total_hours.get(user, 0.0) - internal_total
        if internal_total <= client_total:
            continue
        # Only when some of that internal time went unbilled. A week spent on
        # internal tickets and billed for is not a missed opportunity, and flagging
        # it is the same noise the concentration rule already refuses to make.
        unbilled_total = sum(h for (u, _t), h in per_user_ticket_unbilled.items()
                             if u == user)
        if unbilled_total <= 0:
            continue
        for ticket, hours in sorted(
                ((t, h) for (u, t), h in per_user_ticket.items() if u == user),
                key=lambda item: -item[1]):
            unbilled = per_user_ticket_unbilled.get((user, ticket), 0.0)
            if unbilled <= 0:
                continue        # this ticket was billed; it is not the evidence
            flags.append(Flag(
                "internal_over_client", user, ticket, hours,
                f"this person's week went {internal_total:.2f} h internal against "
                f"{client_total:.2f} h client work; {hours:.2f} h of it on this "
                f"ticket, {unbilled:.2f} h of that non-billable"))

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


# Signals computed per PERSON and TICKET rather than per entry. They carry no entry
# id, so they merge with each other on (user, ticket) instead -- which is right:
# "most of the week on one ticket" and "internal work outweighed client work" are
# two ways of saying the same thing about the same person and ticket.
_AGGREGATE_KINDS = frozenset({"single_ticket_concentration", "internal_over_client"})


def merge_flags(flags: Sequence[Flag]) -> list[MergedFlag]:
    """One row per time entry, carrying every reason that entry tripped.

    Merging on (person, ticket, hours) would have been the obvious key and is
    wrong: emerson.bailey logged two separate 0.47 h entries against ticket 74517 on
    consecutive days, and one real group would have collapsed 34 distinct entries
    into a single row. The ledger's `ID` is unique per entry, so it merges the two
    reasons about one entry while keeping two entries apart.

    Order is preserved from the input, so the caller's worst-first sort survives.
    """
    order: list[tuple] = []
    groups: dict[tuple, list[Flag]] = {}
    for flag in flags:
        if flag.kind in _AGGREGATE_KINDS:
            key = ("aggregate", flag.user, flag.ticket)
        elif flag.entry_id:
            key = ("entry", flag.entry_id)
        else:
            # No id to merge on -- keep it as its own row rather than guessing it
            # is the same entry as something else.
            key = ("unmerged", id(flag))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(flag)

    merged: list[MergedFlag] = []
    for key in order:
        items = groups[key]
        merged.append(MergedFlag(
            kinds=tuple(dict.fromkeys(f.kind for f in items)),
            user=items[0].user,
            ticket=items[0].ticket,
            hours=max(f.hours for f in items),
            details=tuple(dict.fromkeys(f.detail for f in items)),
            entry_id=items[0].entry_id,
        ))
    return merged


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
        if flag.kind in ("single_ticket_concentration", "internal_over_client"):
            continue        # aggregates of entries already counted individually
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
    # The person-level view first: it is the question being asked -- whose week went
    # to internal work instead of clients -- and its rows carry the most hours.
    "internal_over_client": 0,
    # Then a substantial single entry on a client's own ticket. Rare now that it
    # needs 3h+, and the only signal that names a client who could have been billed.
    "client_owned_ticket": 1,
}
_DEFAULT_PRIORITY = 2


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
