"""Application state for the desktop GUI: selection, roster edits, rules.

No PySide6 import here -- see tests/test_gui_state.py's poisoned-import
check, which proves it the same way test_gui_palette.py protects palette.py.
Every Qt widget wires its signals straight into the methods below; none of
the widgets may hold logic of their own, because this module -- and nothing
downstream of it -- is testable with plain pytest and no display attached.

`selected` and `RosterEntry.included` are deliberately two different things.
`included` is the persisted default, edited via set_department/set_included/
add_alias and saved to the roster file. `selected` is the live run-selection
tree (toggle_member/toggle_department), which a caller typically seeds from
`included` on load but can then adjust for a single run without touching the
roster file. Keeping them separate means unchecking someone for "just this
run" never silently rewrites the roster on disk.
"""
from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from wtr.core.model import Deviation, RosterEntry, Settings
from wtr.store.roster import load_roster as _load_roster
from wtr.store.roster import merge_portal_users as _merge_portal_users
from wtr.store.roster import save_roster as _save_roster

if TYPE_CHECKING:
    # Type-only, same reasoning as wtr/store/roster.py: a real import here
    # would drag wtr.portal.roster -> wtr.portal.browser -> playwright into
    # every caller of this module.
    from wtr.portal.roster import PortalUser


def _department_sort_key(name: str) -> tuple[int, str]:
    """Alphabetical, except Management sorts after every real department,
    and the empty-department group -- the undecided members -- sorts last
    of all, so they are visible at the end of the list rather than buried
    inside it."""
    if name == "":
        return (2, "")
    if name == "Management":
        return (1, name.lower())
    return (0, name.lower())


@dataclass
class AppState:
    roster: list[RosterEntry]
    selected: set[str]
    settings: Settings

    # -------------------------------------------------------------- persistence

    @classmethod
    def load(cls, path: Path | None = None) -> "AppState":
        """Load the roster from disk (or the seed, when no file exists yet)
        and seed `selected` from each entry's persisted `included` flag --
        "everyone currently in the report" is the right starting selection.

        A RosterFileUnreadable from a corrupt file is NOT caught here.
        wtr.store.roster raises it on purpose: `save()` below runs on every
        session, so treating a corrupt file as "start from the seed" would
        make the very next save overwrite months of curated departments,
        exclusions and aliases with a 56-entry seed, from one stray comma.
        Presentation is the caller's job -- catch it where a dialog or a
        printed message can show it.
        """
        roster = _load_roster(path)
        selected = {entry.username for entry in roster if entry.included}
        return cls(roster=roster, selected=selected, settings=Settings())

    def save(self, path: Path | None = None) -> Path:
        """Persist the roster exactly as it stands. Thin delegation -- the
        write itself (atomic replace, on-disk schema) lives in
        wtr.store.roster, which already owns that."""
        return _save_roster(self.roster, path)

    def merge_portal_users(self, users: Sequence["PortalUser"]) -> list[Deviation]:
        """Reconcile the roster against the portal's Contoso user list and
        return the deviations for the caller to display.

        A brand-new username is added with included=False (store.roster's
        own rule, so nobody enters a published report un-decided) and,
        because `selected` is never recomputed here, a new joiner lands
        unselected -- the merge only grows `self.roster`, it does not touch
        `self.selected`.
        """
        merged, deviations = _merge_portal_users(self.roster, users)
        self.roster = merged
        return deviations

    # ------------------------------------------------------------- grouping

    def departments(self) -> dict[str, list[RosterEntry]]:
        """Group the whole roster by department, excluding nobody -- the
        editor shows excluded members too, since that is how the user
        changes their mind about them."""
        groups: dict[str, list[RosterEntry]] = {}
        for entry in self.roster:
            groups.setdefault(entry.department, []).append(entry)
        return {name: groups[name] for name in sorted(groups, key=_department_sort_key)}

    def undecided(self) -> list[RosterEntry]:
        """Roster entries with no department, needing a decision -- surfaced
        regardless of their included flag, so an excluded-but-undecided
        member (like the three who logged 26-34 hours in a single week)
        is never buried."""
        return [entry for entry in self.roster if entry.department == ""]

    def filter_members(self, text: str) -> list[RosterEntry]:
        """Case-insensitive substring match over username OR display name."""
        needle = text.lower()
        return [
            entry for entry in self.roster
            if needle in entry.username.lower() or needle in entry.display_name.lower()
        ]

    # ------------------------------------------------------------- selection

    def toggle_member(self, username: str) -> None:
        if username in self.selected:
            self.selected.discard(username)
        else:
            self.selected.add(username)

    def toggle_department(self, name: str, on: bool) -> None:
        for entry in self.departments().get(name, []):
            if on:
                self.selected.add(entry.username)
            else:
                self.selected.discard(entry.username)

    def department_check_state(self, name: str) -> str:
        members = self.departments().get(name, [])
        if not members:
            return "unchecked"
        selected_count = sum(1 for entry in members if entry.username in self.selected)
        if selected_count == 0:
            return "unchecked"
        if selected_count == len(members):
            return "checked"
        return "partial"

    # -------------------------------------------------------------- roster edits

    def _replace_entry(self, username: str, **changes) -> None:
        """Swap one roster entry for a dataclasses.replace() copy, in place.
        RosterEntry is frozen -- this is the only way to edit it that keeps
        the alias-tuple contract intact; object.__setattr__ would work
        around the freeze instead of respecting it.

        Raises KeyError for an unknown username rather than doing nothing.
        A view calling this with a username not on the roster is a bug in
        the view, and this project's governing rule is that nothing
        affecting a number is ever silently dropped -- an edit that
        vanished with no feedback is exactly that."""
        for i, entry in enumerate(self.roster):
            if entry.username == username:
                self.roster[i] = dataclasses.replace(entry, **changes)
                return
        raise KeyError(username)

    def set_department(self, username: str, department: str) -> None:
        self._replace_entry(username, department=department)

    def set_included(self, username: str, on: bool) -> None:
        self._replace_entry(username, included=on)

    def add_alias(self, username: str, alias: str) -> None:
        for entry in self.roster:
            if entry.username == username:
                if alias not in entry.aliases:
                    self._replace_entry(username, aliases=entry.aliases + (alias,))
                return
        raise KeyError(username)

    # -------------------------------------------------------------- rules

    def set_rule(self, name: str, value: float) -> None:
        """Replace one Settings field. Settings is frozen, so this is always
        dataclasses.replace, never an assignment through self.settings.

        Refuses a non-positive regular_days_baseline and leaves the
        previous value in place: Days Reported divides by it, so zero makes
        every average N/A and a negative value inverts the whole report.
        """
        if name == "regular_days_baseline" and value <= 0:
            return
        self.settings = dataclasses.replace(self.settings, **{name: value})

    # -------------------------------------------------------------- run readiness

    def can_run(self) -> tuple[bool, str]:
        if not self.selected:
            return False, "Select at least one member before running the report."
        return True, ""
