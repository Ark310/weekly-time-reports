"""Editable roster table: display name, department, aliases, include flag.

Undecided members — those with no department — sort to the top. That is not a
cosmetic choice: eight real users have no department, and three of them logged
26–34 hours in a single week while excluded from every department total. They are
the first thing this editor exists to resolve, so they must not be buried.

**Username is read-only.** It is the join key to both the ledger's `UserName`
column and the leaves table, so editing it would silently orphan that person's
hours rather than rename them.

Every edit delegates to `AppState`, which owns the `dataclasses.replace` on the
frozen `RosterEntry`. The widget holds no roster of its own.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from wtr.gui.gridcopy import enable_copy

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from wtr.gui.state import AppState

COLUMNS = ("username", "display name", "department", "aliases", "included")
COL = {name: i for i, name in enumerate(COLUMNS)}


class RosterEditor(QWidget):
    """Roster table. Undecided members first, username not editable."""

    roster_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state: AppState | None = None
        self._applying = False

        self.table = QTableWidget(0, len(COLUMNS))
        enable_copy(self.table)
        self.table.setHorizontalHeaderLabels([c.title() for c in COLUMNS])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(
            COL["aliases"], QHeaderView.ResizeMode.Stretch)
        self.table.itemChanged.connect(self._on_item_changed)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)

    # ------------------------------------------------------------------ state

    def set_state(self, state: AppState) -> None:
        self._state = state
        self.refresh()

    def refresh(self) -> None:
        if self._state is None:
            return
        rows = _ordered(self._state)
        self._applying = True
        try:
            self.table.setRowCount(len(rows))
            for row, entry in enumerate(rows):
                username = QTableWidgetItem(entry.username)
                # The join key to the ledger and the leaves table. Editing it
                # would orphan this person's hours, not rename them.
                username.setFlags(username.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row, COL["username"], username)

                self.table.setItem(row, COL["display name"],
                                   QTableWidgetItem(entry.display_name))
                self.table.setItem(row, COL["department"],
                                   QTableWidgetItem(entry.department))
                self.table.setItem(row, COL["aliases"],
                                   QTableWidgetItem(", ".join(entry.aliases)))

                included = QTableWidgetItem()
                included.setFlags(
                    (included.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    & ~Qt.ItemFlag.ItemIsEditable)
                included.setCheckState(
                    Qt.CheckState.Checked if entry.included
                    else Qt.CheckState.Unchecked)
                self.table.setItem(row, COL["included"], included)
        finally:
            self._applying = False

    def row_usernames(self) -> list[str]:
        """Row order as rendered — undecided first. Exposed for tests."""
        return [self.table.item(r, COL["username"]).text()
                for r in range(self.table.rowCount())]

    # ------------------------------------------------------------------ events

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if self._applying or self._state is None:
            return
        row, column = item.row(), item.column()
        username = self.table.item(row, COL["username"]).text()

        if column == COL["department"]:
            self._state.set_department(username, item.text().strip())
        elif column == COL["display name"]:
            self._state.set_display_name(username, item.text().strip())
        elif column == COL["aliases"]:
            # Free text, so a trailing comma is inevitable; AppState.set_aliases
            # drops blanks and duplicates rather than storing them.
            self._state.set_aliases(username, item.text().split(","))
        elif column == COL["included"]:
            self._state.set_included(
                username, item.checkState() == Qt.CheckState.Checked)
        else:
            return

        self.refresh()                  # re-read: ordering may have changed
        self.roster_changed.emit()


def _ordered(state: AppState):
    """Undecided members first, then by department, then by username.

    Sorting is done here rather than in AppState because it is presentation:
    AppState.departments() already defines the department order the tree uses,
    and this table needs a flat ordering with a different priority.
    """
    return sorted(
        state.roster,
        key=lambda e: (bool(e.department.strip()),
                       e.department.lower(),
                       e.username.lower()),
    )
