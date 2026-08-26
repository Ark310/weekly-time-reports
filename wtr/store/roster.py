"""The roster: username -> display name, department, aliases, include flag.

Seeded from Phase 1's recon (56 mappings derived offline from the Department
column of two sample exports) and editable thereafter. Department is NOT on
the portal's user list -- it lives behind the per-user Edit form -- so this
file is the source of truth until someone fills the gaps in.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from wtr.core.model import Deviation, RosterEntry

if TYPE_CHECKING:
    # Type-only: merge_portal_users() below only reads .username/.display_name
    # off each PortalUser, never constructs one. A real import here would
    # pull in wtr.portal.roster -> wtr.portal.browser -> playwright just to
    # load this store module, which wtr.cli imports unconditionally.
    from wtr.portal.roster import PortalUser

SEED_DEPARTMENTS: dict[str, str] = {
    # Business Services
    "Alambert": "Business Services", "oakes": "Business Services",
    "mtalbot": "Business Services", "perry": "Business Services",
    "shaymilan": "Business Services", "uma.bailey": "Business Services",
    "upton": "Business Services", "vance": "Business Services",
    "xavier": "Business Services",
    # CSQA
    "A.Patel": "CSQA", "finley": "CSQA", "fparker": "CSQA", "hjacobs": "CSQA",
    "m.duarte": "CSQA", "quinlan": "CSQA", "zeller": "CSQA",
    # Deployment
    "dallas.brooks": "Deployment", "hayden": "Deployment", "m.chen01": "Deployment",
    "m.joss": "Deployment", "m.peyton": "Deployment",
    "skyler": "Deployment",
    # Confirmed by Abdul on 2026-08-26. He logged 18-43 h in every reported window
    # while unrostered, so every one of those hours counted nowhere -- not in
    # Deployment, not in the Grand Total, not in the company figure.
    "eden.jamie": "Deployment",
    # Development
    "a.kendall": "Development", "aellis": "Development", "alex": "Development",
    "brennan.morgan": "Development", "hollis.yvonne": "Development",
    "lindqvist": "Development", "moretti": "Development", "m.uma": "Development",
    "ollie.selma": "Development", "pryce": "Development",
    "rafael.tanaka": "Development", "Rory": "Development",
    "Sterling.Ferris": "Development", "upton.sandoval": "Development",
    "whitaker.brooks": "Development", "Wynn.Bailey": "Development", "yardley": "Development",
    # Management
    "gilmore": "Management", "wynn": "Management",
    # SQA
    "Brooks.Winslow": "SQA", "calloway.dallas": "SQA", "emerson.bailey": "SQA",
    "Greer": "SQA", "osborne": "SQA", "petrov.brooks": "SQA", "sam": "SQA",
    "s.lachance": "SQA", "taylork": "SQA", "slena": "SQA", "tremont": "SQA",
    "uhartley": "SQA", "wade.jamie": "SQA", "wexlertanaka": "SQA",
    "xavier.hugo": "SQA",
}

# Every published sheet omits these. Department alone does not predict it --
# shaymilan is a team lead and IS included. gilmore and wynn are BOTH seeded
# excluded here, not just wynn -- the design doc rules out the whole
# Management department ("Management (gilmore, wynn) -- excluded"), and the
# Phase 1 engine's own roster fixture and test assert the entire department
# disappears from the report, not one member of it.
SEED_EXCLUDED: set[str] = {
    "gilmore", "wynn",                       # Management, whole department
    "Alambert", "mtalbot", "perry",          # Business Services, never reported
    "finley",                                # CSQA, never reported
}

# A.Patel is the same person as Duarte.Patel. Without this, their four-week
# history splits in two across the rename.
SEED_ALIASES: dict[str, tuple[str, ...]] = {"A.Patel": ("Duarte.Patel",)}


def roster_path() -> Path:
    return Path.home() / ".contoso" / "wtr_roster.json"


def seed_roster() -> list[RosterEntry]:
    """The Phase 1 roster, used when no file exists yet."""
    return [
        RosterEntry(
            username=name,
            display_name=name,
            department=department,
            aliases=SEED_ALIASES.get(name, ()),
            included=name not in SEED_EXCLUDED,
        )
        for name, department in sorted(SEED_DEPARTMENTS.items(),
                                        key=lambda kv: kv[0].lower())
    ]


class RosterFileUnreadable(Exception):
    """The roster file exists but could not be parsed."""


def load_roster(path: Path | None = None) -> list[RosterEntry]:
    """Load the roster. Falls back to the seed only when the file is ABSENT.

    An existing-but-unparseable file **raises**, and that distinction is
    load-bearing rather than pedantic. `cli.run` calls `save_roster` on every
    run, so returning the seed for a corrupt file meant the next run silently
    overwrote it: months of curation — departments assigned to joiners, people
    excluded after leaving, aliases added for renames — replaced by the 56-entry
    seed, unrecoverably, from a single stray comma. Manually excluded leavers
    reappeared at 0 hours, and hand-set departments reverted with no deviation
    at all.
    """
    target = Path(path) if path else roster_path()
    if not target.exists():
        return seed_roster()
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RosterFileUnreadable(
            f"{target} exists but could not be read: {type(exc).__name__}: {exc}. "
            f"Refusing to continue, because the next save would overwrite it and "
            f"the edits in it cannot be recovered. Fix or move the file.") from exc
    return [
        RosterEntry(
            username=e["username"],
            display_name=e.get("display_name", e["username"]),
            department=e.get("department", ""),
            aliases=tuple(e.get("aliases", ())),
            included=bool(e.get("included", True)),
        )
        for e in data.get("members", [])
    ]


def save_roster(entries: Sequence[RosterEntry], path: Path | None = None) -> Path:
    target = Path(path) if path else roster_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {"members": [
        {"username": e.username, "display_name": e.display_name,
         "department": e.department, "aliases": list(e.aliases),
         "included": e.included}
        for e in entries
    ]}
    target.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
                       encoding="utf-8")
    return target


def merge_portal_users(existing: Sequence[RosterEntry],
                        users: Sequence[PortalUser]
                        ) -> tuple[list[RosterEntry], list[Deviation]]:
    """Reconcile the stored roster against the portal's Contoso user list.

    A joiner is added with NO department and included=False, plus a deviation
    -- guessing a department would put someone in the wrong team's average,
    and silently including them would change a published number without
    anyone deciding to. A stored member the portal no longer lists is KEPT
    (their historical hours still count) and flagged -- this check runs
    unconditionally, including when `users` is empty, because an empty portal
    read is exactly the case where every existing member has gone missing.
    A matched username is left entirely untouched: only a brand-new username
    causes any change to the stored roster.
    """
    by_name = {e.username: e for e in existing}
    deviations: list[Deviation] = []
    merged = list(existing)

    for user in users:
        if user.username in by_name:
            continue
        merged.append(RosterEntry(
            username=user.username, display_name=user.display_name,
            department="", aliases=(), included=False))
        deviations.append(Deviation(
            "roster_department_unknown", user.username,
            f"{user.display_name!r} is on the portal but not the roster; "
            f"department unknown, excluded until you set one"))

    if not users and existing:
        # An empty portal list is a FETCH failure, not everyone leaving the
        # company. Flagging all 56 roster members individually would bury the
        # actual problem under 56 misleading "this person is gone" lines, which
        # matters most on the first real run, where these deviations are printed.
        deviations.append(Deviation(
            "roster_portal_list_empty", "roster",
            f"the portal's Contoso user list came back empty while the stored "
            f"roster holds {len(existing)} member(s); the harvest probably "
            f"failed. No member was dropped and no per-member flag was raised."))
    else:
        portal_names = {u.username for u in users}
        for entry in existing:
            if entry.username not in portal_names:
                deviations.append(Deviation(
                    "roster_not_in_portal", entry.username,
                    "on the roster but not in the portal's Contoso user list; "
                    "kept, since historical hours still count"))

    merged.sort(key=lambda e: e.username.lower())
    return merged, deviations
