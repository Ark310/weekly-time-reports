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
    QHeaderView, QLabel, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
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

        # The count lives in its own COLUMN, not appended to the department's
        # label. The label round-trips through _department_from_label to find which
        # department a checkbox belongs to, so "Development 16 of 18" would have to
        # be parsed back apart -- and a department genuinely named with a digit
        # would break it. A second column cannot collide with anything.
        self.summary = QLabel("")
        self.summary.setObjectName("headerSubtitle")

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Department / member", "Selected"])
        # Column 0 takes every remaining pixel and column 1 only what its text
        # needs. Without this Qt splits the width evenly, which left column 0 at
        # checkbox width and the member NAMES invisible -- the tree's entire
        # purpose -- while "4 of 8" sat in a half-empty column beside it.
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(False)
        self.tree.itemChanged.connect(self._on_item_changed)
        from wtr.gui.gridcopy import enable_copy
        enable_copy(self.tree)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.summary)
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

    def _refresh_summary(self) -> None:
        """"45 of 80 people selected" -- the number the report will actually cover.

        Over the whole roster, deliberately, so it stays the answer to "how many am
        I about to report on" whatever is typed in the filter box.
        """
        if self._state is None:
            return
        total = sum(len(members) for members in self._state.departments().values())
        picked = sum(1 for members in self._state.departments().values()
                     for m in members if m.username in self._state.selected)
        departments = len(self._state.departments())
        self.summary.setText(
            f"{picked} of {total} people selected, across {departments} department(s)."
            if picked else
            f"Nobody selected yet - {total} people on the roster.")

    def summary_text(self) -> str:
        return self.summary.text()

    def department_count_text(self, department: str) -> str:
        """The "n of m" shown beside `department`, for tests and probes."""
        for index in range(self.tree.topLevelItemCount()):
            node = self.tree.topLevelItem(index)
            if _department_from_label(node.text(0)) == department:
                return node.text(1)
        return ""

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
                # Counted over the WHOLE department, not the filtered view: while
                # a filter is typed the tree shows a subset, and a count that shrank
                # with it would read as people having been deselected.
                picked = sum(1 for m in members
                             if m.username in self._state.selected)
                node = QTreeWidgetItem([_department_label(department),
                                        f"{picked} of {len(members)}"])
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
            self._refresh_summary()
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
                department = _department_from_label(node.text(0))
                node.setCheckState(0, _CHECK_STATES[
                    self._state.department_check_state(department)])
                members = self._state.departments().get(department, [])
                node.setText(1, f"{sum(1 for m in members if m.username in self._state.selected)}"
                                f" of {len(members)}")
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
