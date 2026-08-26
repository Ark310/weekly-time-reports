"""Department-grouped checkbox tree for choosing who appears in the report.

The widget holds **no selection truth of its own** — every toggle delegates to
`AppState`, and every repaint reads back from it. A second source of selection
state is exactly how a GUI and the workbook it produces come to disagree about
who was in the run.

Filtering is a *view* concern only. A member hidden by the filter box stays
selected: silently dropping someone from the report because a search box was
typed in would be invisible data loss, and this tool decides whether real
people are averaging under seven hours a day.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from wtr.gui.state import AppState

_USERNAME_ROLE = int(Qt.ItemDataRole.UserRole)


class SelectionTree(QWidget):
    """Checkbox tree grouped by department, with type-to-filter."""

    selection_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state: AppState | None = None
        self._filter = ""
        self._applying = False          # guards against itemChanged recursion

        self.filter_box = QLineEdit()
        self.filter_box.setPlaceholderText("Filter by name…")
        self.filter_box.textChanged.connect(self._on_filter_changed)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(1)
        self.tree.setHeaderLabels(["Department / member"])
        self.tree.itemChanged.connect(self._on_item_changed)
        from wtr.gui.gridcopy import enable_copy
        enable_copy(self.tree)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.filter_box)
        layout.addWidget(self.tree)

    # ------------------------------------------------------------------ state

    def set_state(self, state: AppState) -> None:
        self._state = state
        self.refresh()

    @property
    def filter_text(self) -> str:
        return self._filter

    @filter_text.setter
    def filter_text(self, text: str) -> None:
        self.filter_box.setText(text)   # drives _on_filter_changed

    # ------------------------------------------------------------------ render

    def refresh(self) -> None:
        """Rebuild from `AppState`. Cheap enough at 78 members to do wholesale,
        which avoids a partial-update path that could drift from the state."""
        if self._state is None:
            return
        visible = {e.username for e in self._state.filter_members(self._filter)}

        self._applying = True
        try:
            self.tree.clear()
            for department, members in self._state.departments().items():
                shown = [m for m in members if m.username in visible]
                if not shown:
                    continue
                node = QTreeWidgetItem([_department_label(department)])
                node.setFlags(node.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                node.setCheckState(0, _CHECK_STATES[
                    self._state.department_check_state(department)])
                for member in shown:
                    child = QTreeWidgetItem([_member_label(member)])
                    child.setData(0, _USERNAME_ROLE, member.username)
                    child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    child.setCheckState(0, _CHECK_STATES[
                        "checked" if member.username in self._state.selected
                        else "unchecked"])
                    node.addChild(child)
                self.tree.addTopLevelItem(node)
                node.setExpanded(True)
        finally:
            self._applying = False

    # ------------------------------------------------------------------ events

    def _on_filter_changed(self, text: str) -> None:
        self._filter = text
        self.refresh()                  # view-only: selection is untouched

    def _on_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        if self._applying or self._state is None:
            return
        username = item.data(0, _USERNAME_ROLE)
        checked = item.checkState(0) == Qt.CheckState.Checked
        if username is None:
            self._state.toggle_department(
                _department_from_label(item.text(0)), checked)
        elif (username in self._state.selected) != checked:
            self._state.toggle_member(username)
        self._resync_check_states()     # re-read, so tri-states stay honest
        self.selection_changed.emit()

    def _resync_check_states(self) -> None:
        """Re-read every check state from `AppState`, destroying no item.

        Deliberately **not** `refresh()`. This runs inside `itemChanged`, which Qt
        emits from the middle of `QTreeWidgetItem::setData`, and `refresh()` calls
        `tree.clear()` — deleting the very item Qt goes on using once the handler
        returns. That is a use-after-free on the ordinary click path: it crashed
        about half of all full-suite runs with an access violation at a moving
        crash site, and reading freed memory succeeds often enough that it read as
        flakiness rather than a bug.

        Updating in place is also the whole job, not merely the safe version of it:
        a selection toggle changes who is *checked*, never who is *listed* or which
        department they sit under, so the tree's structure is invariant here.
        Rebuilding it was always doing more work than the event called for.
        """
        if self._state is None:
            return
        self._applying = True
        try:
            for i in range(self.tree.topLevelItemCount()):
                node = self.tree.topLevelItem(i)
                node.setCheckState(0, _CHECK_STATES[
                    self._state.department_check_state(
                        _department_from_label(node.text(0)))])
                for j in range(node.childCount()):
                    child = node.child(j)
                    child.setCheckState(0, _CHECK_STATES[
                        "checked"
                        if child.data(0, _USERNAME_ROLE) in self._state.selected
                        else "unchecked"])
        finally:
            self._applying = False


_CHECK_STATES = {
    "checked": Qt.CheckState.Checked,
    "unchecked": Qt.CheckState.Unchecked,
    "partial": Qt.CheckState.PartiallyChecked,
}

_UNDECIDED_LABEL = "(no department — needs a decision)"


def _department_label(department: str) -> str:
    """Empty department renders as a prompt, not a blank row.

    Eight real users have no department and three of them logged 26-34 hours in
    a single week; a blank group header would leave them looking like a rendering
    glitch instead of a decision waiting to be made.
    """
    return department or _UNDECIDED_LABEL


def _department_from_label(label: str) -> str:
    return "" if label == _UNDECIDED_LABEL else label


def _member_label(member) -> str:
    """Show the display name alongside the username when they differ, so the
    tree is searchable by either and readable by humans."""
    if member.display_name and member.display_name != member.username:
        return f"{member.username} — {member.display_name}"
    return member.username
