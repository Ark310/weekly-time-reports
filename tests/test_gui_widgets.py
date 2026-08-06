"""Offscreen smoke tests for the Qt views.

These widgets are deliberately thin: all logic lives in `wtr/gui/state.py`, which
is tested exhaustively without Qt. What is worth testing here is precisely the
part that could not be tested there — that the view **delegates** rather than
keeping a second copy of the truth, and that it renders what it claims to.

Every test runs under `QT_QPA_PLATFORM=offscreen` (set by `tests/conftest.py`),
so nothing opens a real window.
"""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from wtr.core.model import RosterEntry, Settings
from wtr.gui.roster_editor import COL, RosterEditor
from wtr.gui.selection_tree import SelectionTree
from wtr.gui.state import AppState


def _state(entries):
    """entries: (username, display_name, department, included)"""
    roster = [RosterEntry(u, d or u, dept, included=inc)
              for u, d, dept, inc in entries]
    return AppState(roster=roster,
                    selected={e.username for e in roster if e.included},
                    settings=Settings())


def _two_departments():
    return _state([("moretti", "Moretti Zion", "Development", True),
                   ("a", "Brennan", "SQA", True),
                   ("b", "Emerson", "SQA", True)])


def _top_labels(tree: SelectionTree) -> list[str]:
    t = tree.tree
    return [t.topLevelItem(i).text(0) for i in range(t.topLevelItemCount())]


def _dept_node(tree: SelectionTree, label: str):
    t = tree.tree
    for i in range(t.topLevelItemCount()):
        if t.topLevelItem(i).text(0) == label:
            return t.topLevelItem(i)
    raise AssertionError(f"no department node {label!r} in {_top_labels(tree)}")


# --------------------------------------------------------------- SelectionTree

def test_tree_shows_one_node_per_department_with_its_members(qapp):
    tree = SelectionTree()
    tree.set_state(_two_departments())
    assert _top_labels(tree) == ["Development", "SQA"]
    sqa = _dept_node(tree, "SQA")
    assert sqa.childCount() == 2


def test_unchecking_a_department_node_updates_the_state_not_just_the_view(qapp):
    """The view must hold no selection truth of its own. A second source of
    selection state is how a GUI and the workbook it produces come to disagree
    about who was actually in the run."""
    state = _two_departments()
    tree = SelectionTree()
    tree.set_state(state)

    _dept_node(tree, "SQA").setCheckState(0, Qt.CheckState.Unchecked)

    assert state.department_check_state("SQA") == "unchecked"
    assert "a" not in state.selected and "b" not in state.selected
    assert "moretti" in state.selected          # untouched


def test_unchecking_one_member_leaves_its_department_partial(qapp):
    state = _two_departments()
    tree = SelectionTree()
    tree.set_state(state)

    _dept_node(tree, "SQA").child(0).setCheckState(0, Qt.CheckState.Unchecked)

    assert state.department_check_state("SQA") == "partial"
    assert _dept_node(tree, "SQA").checkState(0) == Qt.CheckState.PartiallyChecked


def test_filtering_hides_non_matching_members_but_keeps_them_selected(qapp):
    """Filtering is a view concern. Dropping someone from the report because a
    search box was typed in would be invisible data loss."""
    state = _two_departments()
    tree = SelectionTree()
    tree.set_state(state)
    before = set(state.selected)

    tree.filter_text = "more"

    assert _top_labels(tree) == ["Development"]      # SQA hidden
    assert state.selected == before                  # nobody deselected


def test_an_undecided_member_gets_a_readable_group_header(qapp):
    """Eight real users have no department and three logged 26-34 hours in a
    week. A blank group header would look like a rendering glitch rather than a
    decision waiting to be made."""
    tree = SelectionTree()
    tree.set_state(_state([("M.Remy", "M Remy", "", False)]))
    assert _top_labels(tree) == ["(no department — needs a decision)"]


def test_toggling_an_undecided_group_still_reaches_the_right_department(qapp):
    """The header text is rewritten for humans, so the widget must map it back
    to the empty department rather than toggling a department called
    '(no department ...)' that does not exist."""
    state = _state([("M.Remy", "M Remy", "", False)])
    tree = SelectionTree()
    tree.set_state(state)

    _dept_node(tree, "(no department — needs a decision)").setCheckState(
        0, Qt.CheckState.Checked)

    assert state.selected == {"M.Remy"}


# ---------------------------------------------------------------- RosterEditor

def test_undecided_members_sort_to_the_top(qapp):
    editor = RosterEditor()
    editor.set_state(_state([("moretti", "K", "Development", True),
                             ("M.Remy", "M Remy", "", False)]))
    assert editor.row_usernames()[0] == "M.Remy"


def test_editing_a_department_writes_through_to_the_state(qapp):
    state = _state([("M.Remy", "M Remy", "", False)])
    editor = RosterEditor()
    editor.set_state(state)

    editor.table.item(0, COL["department"]).setText("Deployment")

    assert state.departments()["Deployment"][0].username == "M.Remy"


def test_the_username_column_is_not_editable(qapp):
    """It is the join key to the ledger's UserName and the leaves table, so
    editing it would orphan that person's hours rather than rename them."""
    editor = RosterEditor()
    editor.set_state(_state([("moretti", "K", "Development", True)]))
    flags = editor.table.item(0, COL["username"]).flags()
    assert not (flags & Qt.ItemFlag.ItemIsEditable)


def test_editing_aliases_replaces_the_tuple_and_cleans_free_text(qapp):
    """A trailing comma is inevitable in a free-text cell, and losing the
    Duarte.Patel -> A.Patel alias splits that person's four-week history in two."""
    state = _state([("A.Patel", "Duarte Patel", "CSQA", True)])
    editor = RosterEditor()
    editor.set_state(state)

    editor.table.item(0, COL["aliases"]).setText("Duarte.Patel, , typo ,")

    assert state.departments()["CSQA"][0].aliases == ("Duarte.Patel", "typo")


def test_unchecking_included_writes_through_and_does_not_touch_selection(qapp):
    state = _state([("moretti", "K", "Development", True)])
    editor = RosterEditor()
    editor.set_state(state)
    before = set(state.selected)

    editor.table.item(0, COL["included"]).setCheckState(Qt.CheckState.Unchecked)

    assert state.departments()["Development"][0].included is False
    assert state.selected == before        # include flag and selection are distinct


def test_blanking_a_display_name_falls_back_to_the_username(qapp):
    """A cleared cell must show something identifiable, not an empty row."""
    state = _state([("moretti", "Moretti Zion", "Development", True)])
    editor = RosterEditor()
    editor.set_state(state)

    editor.table.item(0, COL["display name"]).setText("   ")

    assert state.departments()["Development"][0].display_name == "moretti"
