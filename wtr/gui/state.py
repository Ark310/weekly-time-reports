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
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from wtr.core.model import Deviation, RosterEntry, Settings
from wtr.store import config as _config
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
    if name.strip() == "":
        return (2, "")
    if name.strip().lower() == "management":
        # Case- and space-insensitive on purpose: Task 7's department cell is a
        # free-text combo, so a user can type "management" and would otherwise
        # see it sort alphabetically among the real departments.
        return (1, name.lower())
    return (0, name.lower())


@dataclass
class AppState:
    roster: list[RosterEntry]
    selected: set[str]
    settings: Settings
    # Narrows the RESULTS view only. None means every department.
    view_department: str | None = None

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
        return cls(roster=roster, selected=selected, settings=cls._load_settings())

    @staticmethod
    def _load_settings() -> Settings:
        """Rebuild Settings from the persisted config, not from defaults.

        Without this a rules change worked for one session and silently reverted
        on the next launch -- the sort of thing that quietly erodes trust in
        every number the report prints.

        `holiday_locations` is stored as a JSON list but Settings wants a
        frozenset. The engine's location filter compares exactly, so handing it
        a list changes behaviour rather than failing loudly.

        A corrupt or absent settings file falls back to defaults without
        raising, which is `config.load()`'s deliberate behaviour and the right
        asymmetry against the roster: losing tunable rules is recoverable,
        losing a curated roster is not.
        """
        cfg = _config.load()
        defaults = Settings()
        return Settings(
            regular_days_baseline=float(
                cfg.get("regular_days_baseline", defaults.regular_days_baseline)),
            standard_hours=float(cfg.get("standard_hours", defaults.standard_hours)),
            half_day_weight=float(cfg.get("half_day_weight", defaults.half_day_weight)),
            red_threshold=float(cfg.get("red_threshold", defaults.red_threshold)),
            holiday_locations=frozenset(
                cfg.get("holiday_locations") or defaults.holiday_locations),
        )

    def save(self, path: Path | None = None) -> Path:
        """Persist the roster exactly as it stands. Thin delegation -- the
        write itself (atomic replace, on-disk schema) lives in
        wtr.store.roster, which already owns that.

        Also persists the rules, so a baseline set for a holiday week survives a
        restart. The config write merges over everything already on disk:
        `config.save()` merges its argument over DEFAULTS, so writing only the
        five Settings fields would wipe the user's configured `username` and the
        CLI would then fail with "No username configured".
        """
        _config.save({**_config.load(), **self.settings_fields()})
        return _save_roster(self._roster_with_selection_applied(), path)

    def _roster_with_selection_applied(self) -> list[RosterEntry]:
        """The roster with `included` brought into line with `selected`.

        This deliberately CHANGES an earlier design decision, and the reason is
        worth recording. `selected` was a per-run adjustment and `included` the
        persisted default, so ticking somebody in the People tree was transient by
        design. In practice that meant pressing "Save roster & selection" and
        finding the ticks back where they were on the next launch -- reported as
        "the save button doesn't work" and "my roster changes go away and I have to
        start over again".

        A Save button has to mean "make what I am looking at the default". The tick
        is still transient until Save is pressed, which is the honest reading of a
        button that says Save.
        """
        return [replace(entry, included=entry.username in self.selected)
                for entry in self.roster]

    def settings_fields(self) -> dict[str, object]:
        """The Settings fields in the flat, JSON-friendly shape config.py stores.

        holiday_locations goes back out as a sorted list so the file is stable
        between writes -- a frozenset's iteration order is not.
        """
        return {
            "regular_days_baseline": self.settings.regular_days_baseline,
            "standard_hours": self.settings.standard_hours,
            "half_day_weight": self.settings.half_day_weight,
            "red_threshold": self.settings.red_threshold,
            "holiday_locations": sorted(self.settings.holiday_locations),
        }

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

    def set_display_name(self, username: str, display_name: str) -> None:
        """Set the human-readable name shown beside the username.

        The roster editor exposes this as an editable column, and the old
        attendance workbook keyed on full names (`moretti` = "Moretti
        Zion"), so it has to be correctable. Falls back to the username when
        blanked, so a cleared cell shows something identifiable rather than an
        empty row.
        """
        cleaned = display_name.strip() or username
        self._replace_entry(username, display_name=cleaned)

    def set_included(self, username: str, on: bool) -> None:
        self._replace_entry(username, included=on)

    def add_alias(self, username: str, alias: str) -> None:
        for entry in self.roster:
            if entry.username == username:
                if alias not in entry.aliases:
                    self._replace_entry(username, aliases=entry.aliases + (alias,))
                return
        raise KeyError(username)

    def set_aliases(self, username: str, aliases: Sequence[str]) -> None:
        """Replace a member's whole alias tuple.

        Task 7's roster editor edits aliases as a freely-editable cell, so it
        needs replace and not only `add_alias`'s append -- a wrong alias has to
        be removable. Without this the dataclasses.replace lives inside the Qt
        widget, where it cannot be tested without a display.

        Blank entries are dropped and duplicates collapsed, preserving first-seen
        order, because the cell is free text and a trailing comma is inevitable.
        Aliases matter: losing the `Duarte.Patel` -> `A.Patel` alias splits that
        person's four-week history in two and their escalation count goes wrong.
        """
        seen: dict[str, None] = {}
        for alias in aliases:
            cleaned = str(alias).strip()
            if cleaned and cleaned != username:
                seen.setdefault(cleaned, None)
        self._replace_entry(username, aliases=tuple(seen))

    # -------------------------------------------------------------- rules

    # ------------------------------------------------------- results filtering

    def set_view_department(self, name: str | None) -> None:
        """Narrow the RESULTS view to one department, or None for all.

        Purely a view concern, exactly like the selection tree's text filter: it
        never touches `selected`, so what the next run covers cannot silently
        differ from what the screen last showed. Filtering the display and
        filtering the run are two different things and conflating them would let
        someone email a report covering people they had scrolled past.
        """
        self.view_department = name

    def visible_members(self, report) -> list:
        """The report's members, narrowed by `view_department`."""
        members = list(report.members)
        if self.view_department is None:
            return members
        return [m for m in members if m.department == self.view_department]

    def visible_billable_split(self, report) -> tuple[float, float]:
        """(billable, non-billable) over the members currently VISIBLE.

        Must follow the department filter, or the boxes would state a total the
        grid beneath them contradicts.
        """
        members = self.visible_members(report)
        return (sum(m.billable_hours for m in members),
                sum(m.nonbillable_hours for m in members))

    def report_departments(self, report) -> list[str]:
        """Department names present in a report, in the report's own order."""
        return [d.name for d in report.departments]

    def set_rule(self, name: str, value: float) -> None:
        """Replace one Settings field. Settings is frozen, so this is always
        dataclasses.replace, never an assignment through self.settings.

        Refuses a non-positive regular_days_baseline and leaves the
        previous value in place: Days Reported divides by it, so zero makes
        every average N/A and a negative value inverts the whole report.
        """
        if name == "regular_days_baseline" and not value > 0:
            # `not value > 0` rather than `value <= 0`: every NaN comparison is
            # False, so NaN would slip past the latter and make Days Reported
            # NaN for everyone.
            return
        self.settings = dataclasses.replace(self.settings, **{name: value})

    # -------------------------------------------------------------- run readiness

    def can_run(self) -> tuple[bool, str]:
        if not self.selected:
            return False, "Select at least one member before running the report."
        return True, ""
