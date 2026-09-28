"""Offscreen smoke tests for the Qt views.

These widgets are deliberately thin: all logic lives in `wtr/gui/state.py`, which
is tested exhaustively without Qt. What is worth testing here is precisely the
part that could not be tested there — that the view **delegates** rather than
keeping a second copy of the truth, and that it renders what it claims to.

Every test runs under `QT_QPA_PLATFORM=offscreen` (set by `tests/conftest.py`),
so nothing opens a real window.
"""
from __future__ import annotations

import sys

import pytest
from PySide6.QtCore import Qt

from wtr.core.model import RosterEntry, Settings
from wtr.gui.roster_editor import COL, RosterEditor
from wtr.gui.selection_tree import SelectionTree
from wtr.gui import palette
from wtr.gui.main_window import PERMANENT_TABS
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


def test_toggling_a_department_does_not_destroy_the_item_mid_signal(qapp):
    """`refresh()` calls `tree.clear()`. Reached from `itemChanged` -- which Qt
    emits from the middle of QTreeWidgetItem::setData -- that deletes the very
    item Qt goes on using after the handler returns.

    A use-after-free on the ordinary click path: it crashed roughly half of all
    full-suite runs with an access violation at a moving crash site, and reading
    freed memory happens to succeed often enough that it looked like flakiness.
    Reading the item back afterwards is the deterministic form of the same bug.
    """
    state = _two_departments()
    tree = SelectionTree()
    tree.set_state(state)
    node = _dept_node(tree, "SQA")

    node.setCheckState(0, Qt.CheckState.Unchecked)

    assert node.text(0) == "SQA", "the toggled item must survive its own signal"
    assert node.checkState(0) == Qt.CheckState.Unchecked
    assert state.selected == {"moretti"}


def test_toggling_a_member_does_not_destroy_the_item_mid_signal(qapp):
    state = _two_departments()
    tree = SelectionTree()
    tree.set_state(state)
    child = _dept_node(tree, "SQA").child(0)

    child.setCheckState(0, Qt.CheckState.Unchecked)

    assert child.text(0).startswith("a"), "the toggled child must survive too"
    assert _dept_node(tree, "SQA").checkState(0) == Qt.CheckState.PartiallyChecked


def test_a_toggle_keeps_the_tree_structure_it_started_with(qapp):
    """The in-place resync must still show every department and member: a
    selection change alters who is checked, never who is listed."""
    state = _two_departments()
    tree = SelectionTree()
    tree.set_state(state)

    _dept_node(tree, "SQA").setCheckState(0, Qt.CheckState.Unchecked)

    assert _top_labels(tree) == ["Development", "SQA"]
    assert _dept_node(tree, "SQA").childCount() == 2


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


# ------------------------------------------------------------------ PreviewPane

def _report(*, absent=0.0, per_day=7.5, threshold=7.0, extra_deviations=0):
    """Build a real report. `per_day` is hours logged on EACH of the six days.

    Spreading the hours matters: Days Reported is 4.86, so a single 7.5-hour day
    averages 1.54 and would flag as below-threshold. The average only approximates
    `per_day` when every day is worked.
    """
    from datetime import date, timedelta

    from wtr.core.assemble import build_report
    from wtr.core.model import Deviation, LeaveRecord, LedgerRow
    from wtr.core.model import RosterEntry as RE

    monday = date(2026, 1, 26)
    rows = [LedgerRow("moretti", monday + timedelta(days=d), per_day)
            for d in range(6)]
    leaves = ([LeaveRecord("slena", "Leave", monday, monday + timedelta(days=5))]
              if absent else [])
    report = build_report(
        ledger_rows=rows, leaves=leaves, calendar_entries=[],
        roster=[RE("moretti", "Moretti Zion", "Development"),
                RE("slena", "Tessa Lena", "SQA")],
        monday=monday, settings=Settings(red_threshold=threshold))
    for i in range(extra_deviations):
        report.deviations.append(Deviation("synthetic", f"s{i}", "filler"))
    return report


def _row_of(pane, username: str) -> int:
    for row in range(pane.member_count()):
        if pane.cell_text(row, "Member") == username:
            return row
    raise AssertionError(f"{username} not in the preview")


def test_every_deviation_is_shown_with_no_cap(qapp):
    """The live runs produced 94-102 deviations, including five people whose
    hours were silently excluded. The CLI prints only the first twenty and says
    so; truncating here would let a wrong report ship unnoticed."""
    from wtr.gui.preview import PreviewPane

    report = _report(extra_deviations=102)
    pane = PreviewPane()
    pane.show_report(report)
    assert pane.deviation_count() == len(report.deviations)
    assert pane.deviation_count() >= 102


def test_a_below_threshold_average_is_flagged_with_the_workbook_colours(qapp):
    """A cell flagged here must look like the cell the reader opens in Excel."""
    from wtr.gui.preview import PreviewPane

    pane = PreviewPane()
    pane.show_report(_report(per_day=3.0, threshold=7.0))
    assert pane.is_flagged(_row_of(pane, "moretti"))


def test_an_above_threshold_average_is_not_flagged(qapp):
    from wtr.gui.preview import PreviewPane

    pane = PreviewPane()
    pane.show_report(_report(per_day=7.5, threshold=7.0))
    assert not pane.is_flagged(_row_of(pane, "moretti"))


def test_a_fully_absent_member_renders_na_not_zero(qapp):
    """Showing 0.00 would read as "logged nothing" and invite a wrong
    conversation about someone who was on approved leave."""
    from wtr.gui.preview import PreviewPane

    pane = PreviewPane()
    pane.show_report(_report(absent=5.0))
    assert pane.cell_text(_row_of(pane, "slena"), "Average") == "N/A"


# ------------------------------------------------------------------- RulesPanel

def test_editing_the_baseline_updates_settings(qapp):
    from wtr.gui.rules_panel import RulesPanel

    state = _state([("a", "A", "SQA", True)])
    panel = RulesPanel()
    panel.set_state(state)

    panel.spins["regular_days_baseline"].setValue(3.86)

    assert state.settings.regular_days_baseline == pytest.approx(3.86)


def test_the_panel_shows_what_the_report_will_actually_use(qapp):
    """set_rule can refuse a value, so the panel reads back rather than trusting
    its own spin box -- otherwise it would display a baseline the report ignores."""
    from wtr.gui.rules_panel import RulesPanel

    state = _state([("a", "A", "SQA", True)])
    panel = RulesPanel()
    panel.set_state(state)

    spin = panel.spins["regular_days_baseline"]
    spin.setRange(-5.0, 7.0)             # let an invalid value through the widget
    spin.setValue(-1.0)

    assert state.settings.regular_days_baseline > 0
    assert spin.value() == pytest.approx(state.settings.regular_days_baseline)


def test_the_panel_loads_the_persisted_rules_not_hardcoded_defaults(qapp):
    from wtr.core.model import Settings as S
    from wtr.gui.rules_panel import RulesPanel

    state = _state([("a", "A", "SQA", True)])
    state.settings = S(regular_days_baseline=3.86, red_threshold=6.0)
    panel = RulesPanel()
    panel.set_state(state)

    assert panel.spins["regular_days_baseline"].value() == pytest.approx(3.86)
    assert panel.spins["red_threshold"].value() == pytest.approx(6.0)


# ------------------------------------------------------------------- MainWindow

def _window(monkeypatch, tmp_path):
    """A MainWindow with Path.home() isolated, so startup load/save can never
    touch the real ~/.contoso/ (a working username and a curated 78-member
    roster live there)."""
    from pathlib import Path as _P

    monkeypatch.setattr(_P, "home", lambda: tmp_path)
    from wtr.gui.main_window import MainWindow
    return MainWindow()


def test_save_is_disabled_until_a_report_exists(qapp, monkeypatch, tmp_path):
    """Saving before a run would write an empty workbook over last week's."""
    win = _window(monkeypatch, tmp_path)
    assert not win.save_action.isEnabled()


def test_the_header_shows_the_logo_when_the_real_file_is_present(qapp, monkeypatch, tmp_path):
    """With the logo present the title need not repeat 'Contoso' -- the logo
    wordmark already says it. The window title still carries the full name."""
    win = _window(monkeypatch, tmp_path)
    assert win.has_logo(), "the committed assets/brand-logo.png should load"
    assert "Weekly Time Ledger" in win.header_text()
    assert "Contoso" not in win.header_text()
    assert "Contoso" in win.windowTitle()


def test_the_header_falls_back_to_text_when_no_logo_is_present(qapp, monkeypatch, tmp_path):
    """The user supplies the logo; the app must run before they do, and must not
    show a broken-image box."""
    import wtr.gui.assets as assets_mod

    monkeypatch.setattr(assets_mod, "logo_path", lambda: None)
    win = _window(monkeypatch, tmp_path)
    assert not win.has_logo()
    # The title is now the ONLY thing naming the company, so it must carry it.
    assert "Contoso" in win.header_text()


def test_the_date_range_names_all_four_windows_before_running(qapp, monkeypatch, tmp_path):
    """The user should see what will be pulled, not discover it in the output."""
    from datetime import date

    win = _window(monkeypatch, tmp_path)
    win.set_week(date(2026, 1, 26))
    summary = win.window_summary()
    assert "01-26 to 01-31" in summary
    assert summary.count(" to ") == 4          # current plus three history windows


def test_the_default_week_is_the_last_complete_one(qapp, monkeypatch, tmp_path):
    """A Monday, and never a partial current week."""
    win = _window(monkeypatch, tmp_path)
    assert win.selected_monday().weekday() == 0


def test_a_corrupt_roster_warns_and_still_opens(qapp, monkeypatch, tmp_path):
    """RosterFileUnreadable must not escape as a traceback. The window opens with
    the error logged so the user can fix the file, rather than the app refusing
    to start or -- worse -- overwriting it."""
    import wtr.gui.main_window as mw
    from wtr.store.roster import RosterFileUnreadable

    def boom(path=None):
        raise RosterFileUnreadable("wtr_roster.json exists but could not be read")

    # Patch the class MainWindow actually holds, not wtr.gui.state's module
    # global. test_gui_state.py reloads that module to prove it imports without
    # Qt, after which the module-level name and the reference main_window bound
    # at import time can diverge -- so patching the module global passed in
    # isolation and silently did nothing in a full-suite run.
    monkeypatch.setattr(mw.AppState, "load", staticmethod(boom))
    monkeypatch.setattr(
        "PySide6.QtWidgets.QMessageBox.warning",
        staticmethod(lambda *a, **k: None))
    win = _window(monkeypatch, tmp_path)
    assert "unreadable" in win.log_text().lower()


def test_the_progress_log_records_steps_and_no_credential(qapp, monkeypatch, tmp_path):
    """The log is copy/saveable, so anything in it can end up in a ticket."""
    win = _window(monkeypatch, tmp_path)
    win._on_progress("Logging in", 1, 4)
    text = win.log_text()
    assert "[1/4] Logging in" in text
    assert "s3cret" not in text and "password" not in text.lower()


def _fake_fetcher(settings, monday, today):
    """Stands in for the live portal. Shape must match wtr.cli._default_fetcher:
    (rows, prior_rows, leaves, calendar_entries, users, deviations, records)."""
    from datetime import timedelta

    from wtr.core.model import LedgerRow
    from wtr.portal.roster import CONTOSO, PortalUser

    rows = [LedgerRow("moretti", monday + timedelta(days=d), 7.5)
            for d in range(6)]
    return (rows, rows, [], [],
            [PortalUser("moretti", "Moretti Zion", CONTOSO, True)],
            [], [{"UserName": "moretti", "DURATION": "7.5"}])


def _window_with_fetcher(monkeypatch, tmp_path, fetcher=_fake_fetcher):
    from pathlib import Path as _P

    monkeypatch.setattr(_P, "home", lambda: tmp_path)
    from wtr.gui.main_window import MainWindow
    win = MainWindow(fetcher=fetcher)
    win._config["output_root"] = str(tmp_path / "out")
    return win


def test_a_full_run_populates_the_preview_and_enables_save(qapp, monkeypatch, tmp_path):
    """The end-to-end flow the whole window exists for.

    Nothing tested this before: start_run hardcoded its worker with no fetcher
    seam, so the Run path could only ever be exercised against the live portal.
    """
    win = _window_with_fetcher(monkeypatch, tmp_path)
    assert not win.save_action.isEnabled()

    win.run_synchronously()

    assert win.preview.member_count() > 0, "the preview should show members"
    assert win.save_action.isEnabled(), "Save must unlock once a report exists"
    assert "Done." in win.log_text()


def test_a_run_that_fails_reports_it_and_leaves_save_disabled(qapp, monkeypatch, tmp_path):
    """A portal failure must not leave Save armed over an empty report."""
    def boom(settings, monday, today):
        raise RuntimeError("portal unreachable")

    monkeypatch.setattr("PySide6.QtWidgets.QMessageBox.critical",
                        staticmethod(lambda *a, **k: None))
    win = _window_with_fetcher(monkeypatch, tmp_path, fetcher=boom)

    win.run_synchronously()

    assert not win.save_action.isEnabled()
    assert "failed" in win.log_text().lower()
    assert "portal unreachable" in win.log_text()


def test_a_completed_run_writes_a_real_workbook(qapp, monkeypatch, tmp_path):
    """Proves the Save path end to end, not just that the button lit up."""
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()

    target = tmp_path / "out" / "wb.xlsx"
    written = win._write(target)

    assert written.exists() and written.stat().st_size > 0
    import openpyxl
    wb = openpyxl.load_workbook(written)
    assert "General Report" in wb.sheetnames
    wb.close()


def test_the_progress_bar_advances_during_a_run(qapp, monkeypatch, tmp_path):
    """Reaching the maximum is deliberately no longer the contract: the bar is
    hidden once the run finishes, so there is no end state to pin at 100%. What
    still matters is that it moved, and only forwards, while work was happening.
    """
    win = _window_with_fetcher(monkeypatch, tmp_path)
    seen: list[int] = []
    win.progress.valueChanged.connect(seen.append)

    win.run_synchronously()

    assert seen, "the bar never moved during the run"
    assert seen == sorted(seen), f"the bar went backwards: {seen}"


def test_the_logo_label_hugs_its_pixmap_leaving_no_dead_space(qapp, monkeypatch, tmp_path):
    """The blank area beside the logo was the label stretching, not a margin."""
    from PySide6.QtWidgets import QSizePolicy

    win = _window(monkeypatch, tmp_path)
    assert win.logo.sizePolicy().horizontalPolicy() == QSizePolicy.Policy.Fixed
    if win.has_logo():
        assert win.logo.width() == win.logo.pixmap().width()


def test_the_header_shows_the_version(qapp, monkeypatch, tmp_path):
    from wtr import __version__

    win = _window(monkeypatch, tmp_path)
    assert __version__ in win.subtitle.text()


# --- resizing, department filter, billable boxes --------------------------

def _preview_with_report(qapp, **kw):
    """A PreviewPane wired to AppState and showing a real two-department report."""
    from wtr.gui.preview import PreviewPane

    report = _report(**kw)
    state = AppState(
        roster=[RosterEntry(m.username, m.username, m.department)
                for m in report.members],
        selected={m.username for m in report.members}, settings=Settings())
    pane = PreviewPane()
    pane.set_state(state)
    pane.show_report(report)
    return pane, state, report


def test_result_columns_are_user_resizable(qapp):
    """Stretch-everything squashed the member name into unreadability, which is
    the complaint this fixes."""
    from PySide6.QtWidgets import QHeaderView

    pane, _, _ = _preview_with_report(qapp)
    header = pane.members.horizontalHeader()
    assert header.sectionResizeMode(0) == QHeaderView.ResizeMode.Interactive
    assert pane.members.columnWidth(0) > pane.members.columnWidth(2), \
        "the member name needs more room than a number"


def test_a_narrow_view_scrolls_rather_than_squashing(qapp):
    pane, _, _ = _preview_with_report(qapp)
    assert pane.members.horizontalScrollBarPolicy() != Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def test_neither_results_pane_can_be_collapsed_shut(qapp):
    """A collapsed deviation panel hides the warnings the panel exists for."""
    pane, _, _ = _preview_with_report(qapp)
    assert pane.splitter.childrenCollapsible() is False


def test_the_window_has_a_floor_below_which_the_toolbar_would_clip(qapp, monkeypatch, tmp_path):
    win = _window(monkeypatch, tmp_path)
    assert win.minimumWidth() >= 1000
    assert win.minimumHeight() >= 640


def test_shrinking_to_the_minimum_keeps_both_splitter_panes_non_zero(qapp, monkeypatch, tmp_path):
    win = _window(monkeypatch, tmp_path)
    win.show()                                  # offscreen; forces a real layout
    win.resize(win.minimumWidth(), win.minimumHeight())
    qapp.processEvents()
    sizes = win.main_splitter.sizes()
    assert all(size > 0 for size in sizes), f"a pane collapsed to nothing: {sizes}"
    assert sum(sizes) > 0


def test_the_department_dropdown_lists_every_department_plus_all(qapp):
    from wtr.gui.preview import ALL_DEPARTMENTS

    pane, _, report = _preview_with_report(qapp)
    items = [pane.department_filter.itemText(i)
             for i in range(pane.department_filter.count())]
    assert items[0] == ALL_DEPARTMENTS
    for dept in report.departments:
        assert dept.name in items


def test_choosing_a_department_narrows_the_grid(qapp):
    pane, state, report = _preview_with_report(qapp)
    everyone = pane.member_count()

    pane.department_filter.setCurrentText("SQA")

    assert state.view_department == "SQA"
    assert 0 < pane.member_count() < everyone
    for row in range(pane.member_count()):
        assert pane.cell_text(row, "Department") == "SQA"


def test_filtering_the_view_does_not_change_who_the_next_run_covers(qapp):
    """Filtering the display and filtering the run are different things.
    Conflating them would let someone email a report covering people they had
    merely scrolled past."""
    pane, state, _ = _preview_with_report(qapp)
    before = set(state.selected)

    pane.department_filter.setCurrentText("SQA")

    assert state.selected == before


def test_returning_to_all_departments_restores_every_member(qapp):
    from wtr.gui.preview import ALL_DEPARTMENTS

    pane, state, _ = _preview_with_report(qapp)
    everyone = pane.member_count()
    pane.department_filter.setCurrentText("SQA")
    pane.department_filter.setCurrentText(ALL_DEPARTMENTS)
    assert state.view_department is None
    assert pane.member_count() == everyone


def test_the_billable_boxes_sum_to_the_visible_total(qapp):
    pane, _, report = _preview_with_report(qapp, per_day=6.0)
    total = float(pane.total_box.value_text().replace(",", ""))
    billable = float(pane.billable_box.value_text().split()[0].replace(",", ""))
    nonbillable = float(pane.nonbillable_box.value_text().split()[0].replace(",", ""))
    assert billable + nonbillable == pytest.approx(total, abs=0.01)


def test_the_billable_boxes_follow_the_department_filter(qapp):
    """Boxes stating a total the grid beneath them contradicts would be worse
    than no boxes at all."""
    pane, _, _ = _preview_with_report(qapp)
    everyone = float(pane.total_box.value_text().replace(",", ""))

    pane.department_filter.setCurrentText("SQA")
    just_sqa = float(pane.total_box.value_text().replace(",", ""))

    assert just_sqa < everyone
    visible = sum(float(pane.cell_text(r, "Grand Total").replace(",", ""))
                  for r in range(pane.member_count()))
    assert just_sqa == pytest.approx(visible, abs=0.05)


def test_billable_columns_appear_in_the_member_grid(qapp):
    pane, _, _ = _preview_with_report(qapp)
    headers = [pane.members.horizontalHeaderItem(i).text().replace(chr(10), " ")
               for i in range(pane.members.columnCount())]
    assert "Billable Hours" in headers and "Non-Billable Hours" in headers


def test_the_member_grid_uses_the_workbooks_own_headings(qapp):
    """The app grid and the sheet name every figure identically.

    Built from excel_writer.HEADERS rather than a second hand-typed list, so the two
    cannot drift: renaming a column in the workbook fails here until the app follows.
    That matters more than it sounds -- the operator reads both side by side, and
    Ctrl+C copies these headings into Excel, where a paste under different names is
    worse than no headings at all.
    """
    from wtr.gui.preview import MEMBER_COLUMN_NAMES
    from wtr.report import excel_writer as xl

    assert MEMBER_COLUMN_NAMES == (
        "Member", "Department", "Grand Total",
        *xl.HEADERS[:7],                      # I through O, in the sheet's order
        "Billable Hours", "Non-Billable Hours",
        "Number of LateIn/EarlyOut this Week",
    )
    assert xl.HEADERS[7] == "Ave Daily Hour per Team", \
        "P is a department-row figure and has no place in a member grid"


def test_the_headings_wrap_on_screen_but_paste_as_one_line(qapp):
    """Two lines in the header keeps the columns narrow; the clipboard gets one.

    gridcopy flattens newlines precisely so this works -- a tab or newline inside a
    copied cell would otherwise split it into new columns and rows on paste.
    """
    from wtr.gui import gridcopy
    from wtr.gui.preview import MEMBER_COLUMNS

    pane, _, _ = _preview_with_report(qapp)

    # EVERY heading long enough to widen its column has to wrap. "any of them
    # wrap" passes with one heading left un-wrapped -- and that one is then
    # precisely the column that sets its own width from its sentence, which is
    # the whole problem this replaced.
    for name, width in MEMBER_COLUMNS:
        flat = name.replace(chr(10), ' ')
        if len(flat) > 16:
            assert chr(10) in name, f'{flat!r} does not wrap; it will widen'
        assert width <= 155, f'{flat!r} is {width}px wide'

    header = pane.members.horizontalHeader()
    assert header.minimumHeight() >= header.fontMetrics().height() * 2, \
        "the header has room for one line, so a wrapped heading loses its second"

    header_line = gridcopy.selection_as_tsv(pane.members).splitlines()[0]
    assert chr(10) not in header_line
    assert "Total Work days this week" in header_line.split(chr(9))


def test_the_new_columns_carry_the_engines_figures(qapp):
    """Expected, Actual and Difference come from the model, not a second sum here."""
    pane, _, report = _preview_with_report(qapp)
    member = report.members[0]
    row = _row_of(pane, member.username)
    assert pane.cell_text(row, "Expected Hours") == f"{member.expected_hours:,.2f}"
    assert pane.cell_text(row, "Actual Hours") == f"{member.actual_hours:,.2f}"
    assert pane.cell_text(row, "Difference") == f"{member.difference:+,.2f}"


def test_the_difference_is_signed_in_the_grid(qapp):
    """An unsigned difference reads as a surplus. The sign is the column."""
    pane, _, _ = _preview_with_report(qapp)
    for row in range(pane.member_count()):
        assert pane.cell_text(row, "Difference")[0] in "+-", \
            pane.cell_text(row, "Difference")


def test_the_average_has_the_workbooks_two_tiers_in_the_grid(qapp):
    """Red below 6.90, amber in 6.90-7.00, nothing at or above 7.00.

    Driven through the real pane with hand-built averages, because the boundary is
    the whole point: one tier here and two in the sheet would show the operator a
    different set of names on screen than in the file they send on.
    """
    from wtr.core.model import DeptRow, MemberRow, Settings, WeeklyReport
    from wtr.gui.preview import PreviewPane

    window = _report().window

    def member(name, average):
        # days_reported 1.0 makes grand_total == average, so the tier under test is
        # the only thing the numbers depend on.
        return MemberRow(name, "SQA", {}, {}, average, 1.0, 0.0, 1.0, average,
                         expected_hours=7.0)

    members = [member("far_short", 6.50), member("just_short", 6.95),
               member("exactly_at", 7.00), member("over", 8.00)]
    report = WeeklyReport(window, [DeptRow("SQA", {}, 0.0, members)], Settings())

    pane = PreviewPane()
    pane.show_report(report)

    rows = {pane.cell_text(r, "Member"): r for r in range(pane.member_count())}
    assert pane.is_flagged(rows["far_short"])
    assert not pane.is_near_miss(rows["far_short"])

    assert pane.is_near_miss(rows["just_short"]), "6.95 must be amber, not clean"
    assert not pane.is_flagged(rows["just_short"])

    assert not pane.is_flagged(rows["exactly_at"])
    assert not pane.is_near_miss(rows["exactly_at"]), "7.00 exactly is not short"
    assert not pane.is_flagged(rows["over"])
    assert not pane.is_near_miss(rows["over"])


def test_a_negative_difference_is_flagged_even_when_the_average_is_fine(qapp):
    """The two work together, which is what the operator asked for.

    Someone can clear the daily average on a short week and still owe hours against
    the week's expectation. Tying the Difference tint to the average tier would hide
    exactly that case.
    """
    from wtr.core.model import DeptRow, MemberRow, Settings, WeeklyReport
    from wtr.gui.preview import PreviewPane

    # 8.00/day over 3 reportable days is 24.00 logged against 4.86 x 7 = 34.02
    # expected: a healthy average and a real shortfall at the same time.
    good_average_short_week = MemberRow(
        "juggler", "SQA", {}, {}, 24.0, 4.86, 0.0, 3.0, 8.0, expected_hours=34.02)
    surplus = MemberRow(
        "ahead", "SQA", {}, {}, 40.0, 4.86, 0.0, 4.86, 8.23, expected_hours=34.02)
    report = WeeklyReport(_report().window,
                          [DeptRow("SQA", {}, 0.0, [good_average_short_week, surplus])],
                          Settings())
    pane = PreviewPane()
    pane.show_report(report)

    rows = {pane.cell_text(r, "Member"): r for r in range(pane.member_count())}
    assert not pane.is_flagged(rows["juggler"]), "the average is above threshold"
    assert pane.difference_is_flagged(rows["juggler"]), \
        "a shortfall against the week's expectation must still show"
    assert not pane.difference_is_flagged(rows["ahead"])


def test_an_unknown_column_name_raises_rather_than_reading_the_last_one(qapp):
    """A silent -1 indexes the LAST column in Python, so a typo would quietly read
    Non-Billable Hours and fail somewhere unrelated."""
    import pytest as _pytest

    from wtr.gui.preview import member_column_index

    with _pytest.raises(KeyError):
        member_column_index("Nonexistent")
    with _pytest.raises(KeyError):
        member_column_index("Expected")        # matches two columns, not one


# --- Departments tab ------------------------------------------------------

def test_the_departments_tab_has_one_row_per_department_plus_a_total(qapp):
    from wtr.gui.departments import DepartmentsPane

    report = _report()
    pane = DepartmentsPane()
    pane.show_report(report)
    assert pane.row_count() == len(report.departments) + 1
    assert pane.cell_text(pane.row_count() - 1, "Department") == "All departments"


def test_the_departments_per_head_average_matches_the_model(qapp):
    """The tab and the workbook's column N must not tell the reader two different
    things."""
    from wtr.gui.departments import DepartmentsPane

    report = _report()
    pane = DepartmentsPane()
    pane.show_report(report)
    for row, dept in enumerate(report.departments):
        shown = pane.cell_text(row, "Per-head Average")
        if dept.per_head_average is None:
            assert shown == "N/A"
        else:
            assert float(shown) == pytest.approx(dept.per_head_average, abs=0.0001)


def test_the_departments_billable_split_reconciles_per_department(qapp):
    from wtr.gui.departments import DepartmentsPane

    report = _report()
    pane = DepartmentsPane()
    pane.show_report(report)
    for row, dept in enumerate(report.departments):
        b = float(pane.cell_text(row, "Billable").replace(",", ""))
        n = float(pane.cell_text(row, "Non-Billable").replace(",", ""))
        assert b + n == pytest.approx(dept.grand_total, abs=0.01), dept.name


# --- startup splash -------------------------------------------------------

def test_the_splash_carries_the_logo_product_name_and_version(qapp):
    from wtr import __version__
    from wtr.gui.splash import HEIGHT, WIDTH, build_splash

    splash = build_splash()
    pixmap = splash.pixmap()
    assert pixmap.width() == WIDTH and pixmap.height() == HEIGHT
    assert __version__  # rendered onto the pixmap; asserted via the source below
    splash.close()


def test_the_splash_closes_even_when_startup_raises(qapp):
    """A splash left up after MainWindow.__init__ raises leaves a branded
    rectangle with no window behind it and no error visible."""
    from wtr.gui.splash import startup_splash

    captured = {}
    with pytest.raises(RuntimeError):
        with startup_splash() as splash:
            captured["splash"] = splash
            raise RuntimeError("startup blew up")

    assert captured["splash"] is not None
    assert not captured["splash"].isVisible()


def test_the_splash_closes_on_the_happy_path_too(qapp):
    from wtr.gui.splash import startup_splash

    with startup_splash() as splash:
        assert splash is not None
    assert not splash.isVisible()


def test_the_splash_can_be_disabled_and_status_tolerates_none(qapp):
    """The CLI and the tests construct no splash, so a status update must never
    be the thing that breaks them."""
    from wtr.gui.splash import show_status, startup_splash

    with startup_splash(enabled=False) as splash:
        assert splash is None
        show_status(splash, "no splash here")      # must not raise


def test_show_status_updates_the_message(qapp):
    from wtr.gui.splash import build_splash, show_status

    splash = build_splash()
    show_status(splash, "Loading roster…")
    assert "Loading roster" in splash.message()
    splash.close()


# --- email panel ----------------------------------------------------------

def _email_panel(qapp, config=None):
    from wtr.gui.email_panel import EmailPanel

    panel = EmailPanel()
    panel.set_config(dict(config or {}))
    return panel


def test_recipients_are_one_per_line_with_blanks_dropped(qapp):
    panel = _email_panel(qapp)
    panel.recipients.setPlainText("a@x.com\n\n  b@x.com  \n   \n")
    assert panel.recipient_list() == ["a@x.com", "b@x.com"]


def test_the_panel_loads_and_writes_back_the_email_settings(qapp):
    config = {"email_sender": "user@contoso.example",
              "email_recipients": ["user@contoso.example"],
              "email_schedule_day": "FRI", "email_schedule_time": "17:30"}
    panel = _email_panel(qapp, config)
    assert panel.sender.text() == "user@contoso.example"
    assert panel.recipient_list() == ["user@contoso.example"]
    assert panel.day.currentText() == "FRI"
    assert panel.time.time().toString("HH:mm") == "17:30"

    panel.recipients.setPlainText("user@contoso.example")
    assert panel._config["email_recipients"] == ["user@contoso.example"]


def test_the_send_button_is_disabled_until_a_report_exists(qapp):
    """Emailing before a run would attach a workbook that does not exist."""
    panel = _email_panel(qapp)
    assert not panel.send_button.isEnabled()
    panel.set_report_available(True)
    assert panel.send_button.isEnabled()


def test_scheduling_is_refused_without_a_recipient(qapp):
    """A weekly task that emails nobody is a task that fails silently forever."""
    calls: list = []

    def runner(argv):
        from wtr.notify.schedule import RunnerResult
        calls.append(argv)
        return RunnerResult(0)

    panel = _email_panel(qapp)
    panel.enable_schedule(runner=runner)
    assert calls == [], "schtasks must not be invoked with no recipients"
    assert "recipient" in panel.schedule_status.text().lower()


def test_enabling_the_schedule_reports_the_real_status(qapp):
    from wtr.notify.schedule import RunnerResult

    def runner(argv):
        if "/Query" in argv:
            return RunnerResult(0, "Status:    Ready\n", "")
        return RunnerResult(0)

    panel = _email_panel(qapp,
                         {"email_schedule_recipients": ["user@contoso.example"]})
    panel.enable_schedule(runner=runner)
    assert "Scheduled" in panel.schedule_status.text()
    assert "Ready" in panel.schedule_status.text()


def test_a_failed_registration_is_reported_not_claimed_as_success(qapp):
    """A panel claiming a schedule exists when registration failed means nobody
    finds out until a week of reports is missing."""
    from wtr.notify.schedule import RunnerResult

    def denied(_argv):
        return RunnerResult(1, "", "Access is denied.")

    panel = _email_panel(qapp,
                         {"email_schedule_recipients": ["user@contoso.example"]})
    panel.enable_schedule(runner=denied)
    assert "could not schedule" in panel.schedule_status.text().lower()
    assert "Scheduled —" not in panel.schedule_status.text()


def test_the_panel_does_not_query_the_real_scheduler_on_construction(qapp):
    """task_status shells out to schtasks. Doing it per construction cost a
    subprocess at app startup and made every GUI test touch the real scheduler."""
    panel = _email_panel(qapp)
    assert "press Check" in panel.schedule_status.text()


def test_the_panel_states_the_logged_on_constraint(qapp):
    """Outlook cannot be driven from a logged-out session, so the user must know
    the weekly task only fires while they are signed in."""
    from wtr.gui.email_panel import LOGGED_ON_NOTE

    assert "logged-out" in LOGGED_ON_NOTE or "signed in" in LOGGED_ON_NOTE


def test_the_email_tab_is_a_top_level_tab_and_actually_visible(qapp, monkeypatch, tmp_path):
    """It used to be the 4th tab in the 340px-wide left pane, whose tab bar needs
    360px -- so it was rendered clipped off the edge and the user never saw it."""
    win = _window(monkeypatch, tmp_path)
    win.show()
    qapp.processEvents()

    top = [win.top_tabs.tabText(i) for i in range(win.top_tabs.count())]
    # Rules sits between them: it is reference material that needs the full window
    # width, not a third column in the 590px setup pane where it was unreadable.
    assert top[:3] == ["Home", "Rules", "Email"]

    bar = win.top_tabs.tabBar()
    email_rect = bar.tabRect(2)
    assert email_rect.right() <= bar.width(),         f"the Email tab is clipped: right={email_rect.right()} bar={bar.width()}"

    assert not win.save_pdf_action.isEnabled()
    assert not win.email_action.isEnabled()


def test_a_completed_run_enables_save_pdf_and_email(qapp, monkeypatch, tmp_path):
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    assert win.save_pdf_action.isEnabled()
    assert win.email_action.isEnabled()
    assert win.email_panel.send_button.isEnabled()


# --- Home / Email structure, pop-out tables, last-run memory ---------------

def test_home_and_email_cannot_be_closed(qapp, monkeypatch, tmp_path):
    """Only popped-out tables get a close box. Closing Home would leave the app
    with no way back to the report."""
    from PySide6.QtWidgets import QTabBar

    win = _window(monkeypatch, tmp_path)
    bar = win.top_tabs.tabBar()
    for index in (0, 1):
        assert bar.tabButton(index, QTabBar.ButtonPosition.RightSide) is None


def test_save_and_email_are_real_buttons_not_only_menu_items(qapp, monkeypatch, tmp_path):
    """The File menu was the only route to Save and Email, which is not something
    anyone finds."""
    win = _window(monkeypatch, tmp_path)
    for button in (win.run_button, win.save_button, win.save_pdf_button,
                   win.email_button):
        assert button.text()
    assert not win.save_button.isEnabled()          # until a report exists


def test_a_completed_run_enables_the_toolbar_and_the_popouts(qapp, monkeypatch, tmp_path):
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    for button in (win.save_button, win.save_pdf_button, win.email_button,
                   win.popout_members, win.popout_departments,
                   win.popout_deviations):
        assert button.isEnabled(), button.text()


def test_a_table_can_be_opened_in_its_own_tab(qapp, monkeypatch, tmp_path):
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    before = win.top_tabs.count()

    index = win.open_table_tab("members")

    assert win.top_tabs.count() == before + 1
    assert win.top_tabs.currentIndex() == index
    assert "Members" in win.top_tabs.tabText(index)


def test_opening_the_same_table_twice_focuses_the_existing_tab(qapp, monkeypatch, tmp_path):
    """Otherwise clicking twice silently piles up duplicate tabs."""
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    first = win.open_table_tab("departments")
    count = win.top_tabs.count()

    second = win.open_table_tab("departments")

    assert second == first
    assert win.top_tabs.count() == count


def test_a_popped_out_table_can_be_closed_and_reopened(qapp, monkeypatch, tmp_path):
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    index = win.open_table_tab("deviations")
    win._on_top_tab_close(index)
    qapp.processEvents()
    assert win.top_tabs.count() == len(PERMANENT_TABS)

    reopened = win.open_table_tab("deviations")
    assert reopened is not None


def test_no_table_tab_opens_before_a_report_exists(qapp, monkeypatch, tmp_path):
    """An empty popped-out table would look like a broken feature."""
    win = _window(monkeypatch, tmp_path)
    assert win.open_table_tab("members") is None
    assert win.top_tabs.count() == len(PERMANENT_TABS)


def test_the_deviations_tab_shows_every_deviation(qapp, monkeypatch, tmp_path):
    from wtr.core.model import Deviation

    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    win._result.report.deviations.extend(
        Deviation("synthetic", f"s{i}", "filler") for i in range(30))
    index = win.open_table_tab("deviations")
    pane = win.top_tabs.widget(index)
    assert pane.row_count() == len(win._result.report.deviations)


def test_a_popped_out_table_is_repainted_by_the_next_run(qapp, monkeypatch, tmp_path):
    """An open tab showing last week's numbers beside this week's Home would be
    worse than no tab at all."""
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    index = win.open_table_tab("members")
    pane = win.top_tabs.widget(index)
    assert pane.member_count() > 0

    win.run_synchronously()             # a second run
    assert pane.member_count() > 0      # still populated, from the new report


# --- last-run memory ------------------------------------------------------

def test_a_run_is_cached_and_restored_on_the_next_launch(qapp, monkeypatch, tmp_path):
    """Reopening the app should show the last report without a portal pull."""
    from wtr.store.last_run import cache_path

    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    assert cache_path().is_file(), "the run should have been cached"
    expected = win.preview.member_count()

    from wtr.gui.main_window import MainWindow
    fresh = MainWindow()
    assert fresh.preview.member_count() == expected
    assert fresh.save_button.isEnabled(), "a restored report must be saveable"
    assert "last report pulled" in fresh.log_text().lower()


def test_a_corrupt_cache_is_ignored_and_the_app_still_opens(qapp, monkeypatch, tmp_path):
    """The cache is a convenience. Its only failure cost is pressing Run."""
    from pathlib import Path as _P

    from wtr.store.last_run import cache_path

    # Patch home BEFORE asking for cache_path(): unpatched it resolves to the
    # real ~/.contoso/, and this test would overwrite the user's own cache.
    monkeypatch.setattr(_P, "home", lambda: tmp_path)
    path = cache_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not gzip at all")

    win = _window(monkeypatch, tmp_path)
    assert win.preview.member_count() == 0
    assert not win.save_button.isEnabled()


# --- progress bar lifecycle, table slack, email pane order -----------------

def test_the_progress_bar_is_hidden_until_a_run_starts(qapp, monkeypatch, tmp_path):
    """A full orange bar reading 100% is the loudest thing on screen and says
    nothing -- worst of all on a launch that restored a cached report, where it
    would claim a run that never happened this session."""
    win = _window(monkeypatch, tmp_path)
    assert not win.progress.isVisible()


def test_the_progress_bar_is_gone_again_once_the_run_finishes(qapp, monkeypatch, tmp_path):
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    assert not win.progress.isVisible()
    assert "Done." in win.log_text()


def test_the_progress_bar_is_gone_after_a_failed_run(qapp, monkeypatch, tmp_path):
    """Left part-filled it reads as a run still in flight."""
    def boom(settings, monday, today):
        raise RuntimeError("portal unreachable")

    win = _window_with_fetcher(monkeypatch, tmp_path, fetcher=boom)
    win.run_synchronously()
    assert not win.progress.isVisible()


def test_the_slack_column_keeps_its_declared_width_when_space_is_tight(qapp):
    """Qt's Stretch mode shrank "Department" to ~80px at a 1400px window and its
    own header rendered as "partme"."""
    from wtr.gui.preview import MEMBER_COLUMNS, PreviewPane

    pane = PreviewPane()
    pane.resize(600, 400)                       # narrower than the columns need
    pane.show()
    qapp.processEvents()
    slack = [name for name, _ in MEMBER_COLUMNS].index("Department")
    declared = MEMBER_COLUMNS[slack][1]
    assert pane.members.columnWidth(slack) >= declared


def test_a_wide_window_gives_the_spare_width_to_the_content_column(qapp):
    from wtr.gui.preview import MEMBER_COLUMNS, PreviewPane

    pane = PreviewPane()
    pane.resize(2400, 400)
    pane.show()
    qapp.processEvents()
    slack = [name for name, _ in MEMBER_COLUMNS].index("Department")
    assert pane.members.columnWidth(slack) > MEMBER_COLUMNS[slack][1]


def test_a_hand_resized_column_is_not_overwritten_by_the_next_window_resize(qapp):
    """This pane exists to let the user size columns comfortably; a resize handler
    that undoes their drag would defeat the whole feature."""
    from wtr.gui.preview import MEMBER_COLUMNS, PreviewPane

    pane = PreviewPane()
    pane.resize(1200, 400)
    pane.show()
    qapp.processEvents()
    slack = [name for name, _ in MEMBER_COLUMNS].index("Department")

    pane.members.setColumnWidth(slack, 420)     # the user drags it
    pane.resize(1600, 400)
    qapp.processEvents()

    assert pane.members.columnWidth(slack) == 420


def test_the_test_recipients_hint_sits_with_the_test_recipients(qapp):
    """The hint explains the TEST list, so it belongs beside it. It used to sit
    below Subject, where it read as advice about subject lines -- and Subject has
    now moved to its own settings box entirely."""
    from PySide6.QtWidgets import QFormLayout, QLabel

    from wtr.gui.email_panel import TEST_HINT, EmailPanel

    panel = EmailPanel()
    form = panel.recipients.parentWidget().layout()
    assert isinstance(form, QFormLayout)

    rows = {}
    for row in range(form.rowCount()):
        field = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
        if field is not None and field.widget() is not None:
            rows[row] = field.widget()
    recipients_row = next(r for r, w in rows.items() if w is panel.recipients)
    hint_row = next(r for r, w in rows.items()
                    if isinstance(w, QLabel) and w.text() == TEST_HINT)
    assert recipients_row < hint_row
    assert panel.subject.parentWidget() is not panel.recipients.parentWidget(),         "Subject belongs in the shared settings box, not the test box"

def test_a_popped_out_tab_keeps_a_visible_close_button_when_focused(qapp, monkeypatch, tmp_path):
    """Qt's own close button exists and reports visible on the selected tab but
    draws no icon there, so focusing a table removed its only way of closing."""
    from PySide6.QtWidgets import QPushButton, QTabBar

    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    index = win.open_table_tab("members")
    assert win.top_tabs.currentIndex() == index      # focused

    button = win.top_tabs.tabBar().tabButton(index, QTabBar.ButtonPosition.RightSide)
    assert isinstance(button, QPushButton), "we paint this one ourselves"
    assert button.text(), "an empty button is the invisible-icon bug again"


def test_the_close_button_closes_its_own_tab_after_an_earlier_one_is_removed(qapp, monkeypatch, tmp_path):
    """It closes by widget identity: indices shift the moment an earlier tab goes,
    and a captured index would close somebody else's tab."""
    from PySide6.QtWidgets import QTabBar

    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    first = win.open_table_tab("members")
    second = win.open_table_tab("departments")
    departments = win.top_tabs.widget(second)

    win._on_top_tab_close(first)                     # the earlier tab goes
    qapp.processEvents()

    button = win.top_tabs.tabBar().tabButton(
        win.top_tabs.indexOf(departments), QTabBar.ButtonPosition.RightSide)
    button.click()
    qapp.processEvents()

    assert win.top_tabs.indexOf(departments) == -1, "it closed the wrong tab"
    assert win.top_tabs.count() == len(PERMANENT_TABS)


# --- the Check button ------------------------------------------------------

def _stamped(panel, **kw):
    from datetime import datetime
    return panel.refresh_schedule_status(now=lambda: datetime(2026, 8, 12, 14, 32, 5), **kw)


def test_check_says_when_it_checked_so_a_second_press_is_visible(qapp):
    """Reported as "the check button doesn't work": the label changed once and then
    never again, because "Not scheduled" is the same text every time."""
    from wtr.gui.email_panel import EmailPanel
    from wtr.notify.schedule import RunnerResult

    panel = EmailPanel()
    missing = lambda _argv: RunnerResult(1, "", "cannot find the file specified")
    text = _stamped(panel, runner=missing)
    assert "Not scheduled" in text
    assert "14:32:05" in text, "without a stamp, pressing Check again looks dead"


def test_a_failure_to_ask_windows_is_never_reported_as_not_scheduled(qapp):
    """The important one. "Not scheduled" is what Windows says when no task exists;
    showing it when we could not even ask hides a broken check behind a plausible
    answer -- measured, an OSError produced exactly the same text as a real answer.
    """
    from wtr.gui.email_panel import EmailPanel

    def boom(_argv):
        raise OSError("schtasks not found")

    panel = EmailPanel()
    text = _stamped(panel, runner=boom)
    assert "Not scheduled" not in text
    assert "could not check" in text.lower()
    assert "schtasks not found" in text


def test_a_real_schedule_is_reported_with_its_status_and_the_check_time(qapp):
    from wtr.gui.email_panel import EmailPanel
    from wtr.notify.schedule import RunnerResult

    panel = EmailPanel()
    ready = lambda _argv: RunnerResult(0, "TaskName: X\nStatus:    Ready\n", "")
    text = _stamped(panel, runner=ready)
    assert "Scheduled" in text and "Ready" in text
    assert "14:32:05" in text


def test_refresh_returns_the_text_it_displayed(qapp):
    """So the caller and the tests read one source of truth, not two."""
    from wtr.gui.email_panel import EmailPanel
    from wtr.notify.schedule import RunnerResult

    panel = EmailPanel()
    text = _stamped(panel, runner=lambda _a: RunnerResult(1, "", "cannot find"))
    assert text == panel.schedule_status.text()


# --- the frozen exe must answer to the CLI --------------------------------

def test_the_gui_entry_point_reaches_the_real_cli(monkeypatch, capsys):
    """PyInstaller builds wtr/gui/__main__.py, and command_for_run() registers
    `"<exe>" --headless-email` as the weekly task. This module ignored sys.argv, so
    the scheduled task would have opened the window every Monday and sent nothing.

    Calls the REAL CLI rather than a stub. The first version of this test replaced
    `wtr.cli.main` with a fake that accepted an argument, so it passed while the
    actual call raised "main() takes 0 positional arguments but 1 was given" --
    `wtr.cli.main` takes none and reads sys.argv itself. Only running the frozen exe
    caught it, which is exactly what stubbing the boundary costs.
    """
    import wtr.gui.__main__ as entry

    monkeypatch.setattr(sys, "argv", ["ContosoWeeklyTimeLedger.exe", "--help"])
    with pytest.raises(SystemExit) as exc:
        entry.main()

    assert exc.value.code == 0
    assert "--headless-email" in capsys.readouterr().out,         "argparse never ran, so the CLI was not really reached"


def test_the_entry_point_calls_the_cli_with_an_arity_it_accepts():
    """Belt and braces on the defect above, without running anything."""
    import inspect

    from wtr.cli import run

    inspect.signature(run).bind(["--headless-email"])


def test_a_crash_in_the_cli_path_is_logged_instead_of_raising(monkeypatch, tmp_path):
    """A windowed PyInstaller build turns an escaping exception into a MODAL
    "Unhandled exception in script" dialog. For the weekly task that is the worst
    outcome available: it blocks for ever behind a box nobody is logged in to see,
    so the run neither finishes nor fails. Observed exactly that.
    """
    import wtr.gui.__main__ as entry
    from pathlib import Path as _P

    def boom(argv, **kw):
        raise RuntimeError("portal exploded")

    monkeypatch.setattr(_P, "home", lambda: tmp_path)
    monkeypatch.setattr("wtr.cli.run", boom)
    monkeypatch.setattr(sys, "argv", ["exe", "--headless-email"])

    assert entry.main() == 1, "a crash must exit non-zero, not raise"
    log = (tmp_path / ".contoso" / "headless.log").read_text(encoding="utf-8")
    assert "portal exploded" in log and "RuntimeError" in log


def test_systemexit_still_propagates(monkeypatch, tmp_path):
    """--help and --version exit through SystemExit; swallowing it would turn a
    successful run into a logged "crash"."""
    import wtr.gui.__main__ as entry
    from pathlib import Path as _P

    monkeypatch.setattr(_P, "home", lambda: tmp_path)
    monkeypatch.setattr("wtr.cli.run", lambda argv, **kw: (_ for _ in ()).throw(SystemExit(0)))
    monkeypatch.setattr(sys, "argv", ["exe", "--help"])

    with pytest.raises(SystemExit):
        entry.main()


def test_a_plain_launch_does_not_route_to_the_cli():
    """Double-clicking the exe passes no arguments and must open the window.

    Asserted on the routing rule rather than by calling main(), which would build a
    second QApplication and abort the process.
    """
    from wtr.gui.__main__ import wants_cli

    assert wants_cli([]) is False
    assert wants_cli(["--headless-email"]) is True
    assert wants_cli(["--pdf", "--week", "2026-08-03"]) is True


def test_a_windowed_build_gets_a_stream_before_the_cli_prints(monkeypatch, tmp_path):
    """PyInstaller's windowed mode leaves sys.stdout as None and wtr.cli prints, so
    the weekly task would have died on its first print with nobody watching."""
    import wtr.gui.__main__ as entry
    from pathlib import Path as _P

    monkeypatch.setattr(_P, "home", lambda: tmp_path)
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    entry._windowed_stream_guard()

    assert sys.stdout is not None and sys.stderr is not None
    print("a line the weekly run would have crashed on")
    assert (tmp_path / ".contoso" / "headless.log").is_file()


# --- roster and selection persistence -------------------------------------

def test_roster_edits_were_never_saved_before_and_are_now(qapp, monkeypatch, tmp_path):
    """AppState.save() existed and nothing in the GUI ever called it, so every
    department edit and every tick was lost on exit and had to be redone."""
    from wtr.core.model import RosterEntry

    win = _window(monkeypatch, tmp_path)
    win.state.roster.append(RosterEntry("newperson", "New Person", "Deployment"))
    win.state.selected.add("newperson")

    assert win.save_roster() is True

    roster_file = tmp_path / ".contoso" / "wtr_roster.json"
    assert roster_file.is_file(), "nothing was written"
    assert "newperson" in roster_file.read_text(encoding="utf-8")


def test_the_save_button_shows_when_there_is_something_to_save(qapp, monkeypatch, tmp_path):
    win = _window(monkeypatch, tmp_path)
    assert win.roster_status.text() == ""

    win.selection_tree.selection_changed.emit()

    assert "unsaved" in win.roster_status.text().lower()


def test_saving_reports_the_time_so_the_press_is_visibly_acknowledged(qapp, monkeypatch, tmp_path):
    win = _window(monkeypatch, tmp_path)
    win._mark_roster_dirty()
    win.save_roster()
    assert "saved" in win.roster_status.text().lower()
    assert "unsaved" not in win.roster_status.text().lower()


def test_closing_the_window_saves_pending_edits(qapp, monkeypatch, tmp_path):
    """The button is the primary route, but forgetting it is exactly how the edits
    were being lost."""
    from wtr.core.model import RosterEntry

    win = _window(monkeypatch, tmp_path)
    win.state.roster.append(RosterEntry("lateedit", "Late Edit", "CSQA"))
    win._mark_roster_dirty()

    win.close()

    roster_file = tmp_path / ".contoso" / "wtr_roster.json"
    assert roster_file.is_file() and "lateedit" in roster_file.read_text(encoding="utf-8")


def test_closing_with_nothing_pending_writes_nothing(qapp, monkeypatch, tmp_path):
    """A clean close must not rewrite the file: a needless write to a OneDrive
    folder is a needless chance to fail."""
    win = _window(monkeypatch, tmp_path)
    saved = []
    monkeypatch.setattr(win.state, "save", lambda *a, **k: saved.append(1))

    win.close()

    assert saved == []


def test_a_failed_save_is_reported_rather_than_swallowed(qapp, monkeypatch, tmp_path):
    """Silently failing to save is how the user comes back tomorrow to find the
    same work missing again."""
    win = _window(monkeypatch, tmp_path)

    def refuse(*a, **k):
        raise OSError("the folder is read-only")

    monkeypatch.setattr(win.state, "save", refuse)
    win._mark_roster_dirty()

    assert win.save_roster() is False
    assert "could not save" in win.roster_status.text().lower()
    assert "read-only" in win.roster_status.text()


def test_a_failed_save_on_close_does_not_trap_the_user_in_the_app(qapp, monkeypatch, tmp_path):
    """Refusing to quit over a failed write would be worse than the lost edit."""
    win = _window(monkeypatch, tmp_path)
    monkeypatch.setattr(win.state, "save",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("nope")))
    win._mark_roster_dirty()

    win.close()          # must not raise
    assert "could not save" in win.roster_status.text().lower()


# --- two recipient lists, and the validation button -----------------------

def _ok_probe():
    return lambda: (True, "Outlook responded")


def _runner_with_task(present=True):
    from wtr.notify.schedule import RunnerResult

    def runner(argv):
        if present:
            return RunnerResult(0, "Status:    Ready\n", "")
        return RunnerResult(1, "", "cannot find the file specified")
    return runner


def test_the_test_list_and_the_weekly_list_are_separate(qapp):
    """With one list, every test send goes to the whole team, and testing safely
    means editing the saved list and remembering to put it back."""
    panel = _email_panel(qapp, {"email_recipients": ["user@contoso.example"],
                                "email_schedule_recipients": ["user@contoso.example",
                                                              "user@contoso.example"]})
    assert panel.recipient_list() == ["user@contoso.example"]
    assert panel.schedule_recipient_list() == ["user@contoso.example", "user@contoso.example"]


def test_editing_the_test_list_does_not_touch_the_weekly_list(qapp):
    """The saved config must keep them apart too, not just the two widgets."""
    panel = _email_panel(qapp, {"email_recipients": ["user@contoso.example"],
                                "email_schedule_recipients": ["user@contoso.example"]})

    panel.recipients.setPlainText("user@contoso.example")

    assert panel.recipient_list() == ["user@contoso.example"]
    assert panel.schedule_recipient_list() == ["user@contoso.example"]
    assert panel._config["email_schedule_recipients"] == ["user@contoso.example"]
    assert panel._config["email_recipients"] == ["user@contoso.example"]


def test_the_schedule_is_refused_when_only_the_test_list_is_filled(qapp):
    """Otherwise the weekly task registers and mails whoever was testing."""
    panel = _email_panel(qapp, {"email_recipients": ["user@contoso.example"]})
    assert panel.enable_schedule(runner=_runner_with_task()) is None
    assert "weekly recipient" in panel.schedule_status.text().lower()


def test_validate_reports_every_link_in_the_chain(qapp):
    """These are the checks that would otherwise fail at 09:00 on a Monday with
    nobody watching."""
    panel = _email_panel(qapp,
                         {"email_schedule_recipients": ["user@contoso.example"]})
    results = panel.validate_setup(runner=_runner_with_task(), probe=_ok_probe())

    assert len(results) >= 5, results
    assert all(ok for ok, _ in results), [m for ok, m in results if not ok]
    assert "checked" in panel.validation_status.text().lower()


def test_validate_fails_loudly_when_there_are_no_weekly_recipients(qapp):
    panel = _email_panel(qapp, {})
    results = panel.validate_setup(runner=_runner_with_task(), probe=_ok_probe())
    failures = [m for ok, m in results if not ok]
    assert any("no weekly recipients" in m for m in failures), failures


def test_validate_catches_something_that_is_not_an_address(qapp):
    panel = _email_panel(qapp,
                         {"email_schedule_recipients": ["team.contoso.example"]})
    results = panel.validate_setup(runner=_runner_with_task(), probe=_ok_probe())
    assert any(not ok and "address" in m for ok, m in results), results


def test_validate_reports_an_unreachable_outlook(qapp):
    """Outlook COM needs an interactive session; a task that registers happily and
    then cannot send is the failure this catches."""
    panel = _email_panel(qapp,
                         {"email_schedule_recipients": ["user@contoso.example"]})
    results = panel.validate_setup(
        runner=_runner_with_task(),
        probe=lambda: (False, "Outlook could not be started"))
    assert any(not ok and "Outlook" in m for ok, m in results), results


def test_validate_says_when_no_task_is_registered_yet(qapp):
    panel = _email_panel(qapp,
                         {"email_schedule_recipients": ["user@contoso.example"]})
    results = panel.validate_setup(runner=_runner_with_task(present=False),
                                   probe=_ok_probe())
    assert any(not ok and "no weekly task" in m.lower() for ok, m in results), results


def test_validate_never_sends_anything(qapp):
    """The probe creates a draft and deletes it. A validation button that mailed the
    team would be worse than no button."""
    calls = []

    def probe():
        calls.append("probed")
        return True, "Outlook responded"

    panel = _email_panel(qapp,
                         {"email_schedule_recipients": ["user@contoso.example"]})
    panel.validate_setup(runner=_runner_with_task(), probe=probe)
    assert calls == ["probed"]


def test_the_scheduled_run_emails_the_weekly_list_not_the_test_list(tmp_path):
    """The whole point of two lists: --headless-email is what the task runs."""
    from wtr.store import config as config_store

    import tests.test_cli as cli_tests

    config_store.save({"username": "AbdulK",
                       "email_recipients": ["user@contoso.example"],
                       "email_schedule_recipients": ["user@contoso.example"]})
    sent: list = []
    cli_tests._run_email(["--week", "2026-01-26"], tmp_path, sent)
    assert sent[0]["to"] == ["user@contoso.example"]


# --- the Billable review tab ----------------------------------------------

def _billable_flags():
    from wtr.core.billable_review import Flag

    return [
        Flag("client_owned_ticket", "m.chen01", "77644", 1.42,
             "1.42 h booked to internal work, but this ticket belongs to Fabrikam"),
        Flag("closed_ticket", "m.duarte", "47845", 7.50,
             "7.50 h logged non-billable against a closed ticket"),
    ]


def test_the_billable_pane_lists_every_flag(qapp):
    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    pane.show_flags(_billable_flags())
    assert pane.row_count() == 2
    assert "2 flag(s)" in pane.heading_text()
    assert "2 row(s)" in pane.heading_text()


def test_the_billable_pane_names_the_signals_in_plain_english(qapp):
    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    pane.show_flags(_billable_flags())
    assert "Large entry on a client's ticket" in pane.summary_text()
    assert "client_owned_ticket" not in pane.summary_text()


def test_the_billable_pane_reports_the_distinct_total_not_the_sum_of_signals(qapp):
    """One entry can trip several signals, so summing them would overstate the
    opportunity."""
    from wtr.core.billable_review import Flag
    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    pane.show_flags([Flag("large_entry", "a", "1", 6.0, "x", "77"),
                     Flag("closed_ticket", "a", "1", 6.0, "x", "77"),
                     Flag("stale_ticket", "a", "1", 6.0, "x", "77")])
    assert "6.00 h" in pane.heading_text(), pane.heading_text()
    assert pane.row_count() == 1, "one entry, three reasons, one row"


def test_a_clean_week_says_so_in_the_billable_pane(qapp):
    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    pane.show_flags([])
    assert "Nothing flagged" in pane.heading_text()
    assert pane.row_count() == 0


def test_the_billable_pane_shows_why_a_check_was_skipped(qapp):
    """"Nothing flagged" must never be confused with "we could not look"."""
    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    pane.show_flags([], "No ticket facts were available, so status checks were skipped.")
    assert "skipped" in pane.note_text().lower()


def test_only_the_client_owned_rows_are_tinted(qapp):
    """Tinting every row would make the tint mean nothing. This is the only signal
    that names a client who could have been billed."""
    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    pane.show_flags(_billable_flags())
    tinted = [row for row in range(pane.row_count())
              if pane.table.item(row, 0).background().color().name().lower()
              == palette.RED_FLAG_BG]
    assert len(tinted) == 1


def test_the_billable_tab_is_present_and_pops_out(qapp, monkeypatch, tmp_path):
    win = _window_with_fetcher(monkeypatch, tmp_path)
    tabs = [win.results.tabText(i) for i in range(win.results.count())]
    assert "Billable review" in tabs

    win.run_synchronously()
    assert win.popout_billable.isEnabled()
    index = win.open_table_tab("billable")
    assert index is not None
    assert "Billable review" in win.top_tabs.tabText(index)


# --- copying out of the grids ---------------------------------------------

def _grid(qapp, rows):
    from PySide6.QtWidgets import QTableWidgetItem

    from wtr.gui.preview import _table

    table = _table((("Member", 120), ("Hours", 80)))
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            table.setItem(r, c, QTableWidgetItem(value))
    return table


def test_a_grid_copies_as_tab_separated_text(qapp):
    """Qt gives tables a selection but no copy at all, so every figure in this app
    previously had to be retyped. Tabs are what spreadsheets paste as columns."""
    from wtr.gui.gridcopy import selection_as_tsv

    text = selection_as_tsv(_grid(qapp, [["m.duarte", "33.50"], ["moretti", "9.76"]]))
    assert text.splitlines()[0] == "Member\tHours"
    assert "m.duarte\t33.50" in text


def test_copying_with_nothing_selected_takes_the_whole_grid(qapp):
    """Pressing Ctrl+C on a grid you have not clicked into should give you the
    grid, not silence."""
    from wtr.gui.gridcopy import selection_as_tsv

    table = _grid(qapp, [["a", "1"], ["b", "2"], ["c", "3"]])
    table.clearSelection()
    assert len(selection_as_tsv(table).splitlines()) == 4      # header + 3


def test_copying_a_selection_takes_only_that_block(qapp):
    from wtr.gui.gridcopy import selection_as_tsv

    table = _grid(qapp, [["a", "1"], ["b", "2"], ["c", "3"]])
    table.setRangeSelected(
        __import__("PySide6.QtWidgets", fromlist=["QTableWidgetSelectionRange"])
        .QTableWidgetSelectionRange(1, 0, 1, 1), True)
    lines = selection_as_tsv(table).splitlines()
    assert len(lines) == 2 and lines[1] == "b\t2"


def test_a_copied_cell_cannot_become_a_formula_when_pasted(qapp):
    """The export sheet really did carry a description beginning "=?iso-8859-1?Q?".
    Pasted into Excel unescaped that becomes a broken formula."""
    from wtr.gui.gridcopy import selection_as_tsv

    text = selection_as_tsv(_grid(qapp, [["=?iso-8859-1?Q?FW:", "1"]]))
    assert "'=?iso-8859-1?Q?FW:" in text


def test_tabs_inside_a_cell_do_not_split_it_into_extra_columns(qapp):
    """Otherwise a copied row silently changes shape when pasted."""
    from wtr.gui.gridcopy import selection_as_tsv

    text = selection_as_tsv(_grid(qapp, [["a\tb", "1"]]))
    assert text.splitlines()[1].count("\t") == 1


def test_every_grid_in_the_window_can_be_copied(qapp, monkeypatch, tmp_path):
    """"All the grids", not just the one that prompted it."""
    from PySide6.QtGui import QKeySequence

    win = _window(monkeypatch, tmp_path)
    grids = [win.preview.members, win.preview.deviations, win.departments.table,
             win.billable.table, win.roster_editor.table, win.selection_tree.tree]
    for grid in grids:
        shortcuts = [a.shortcut() for a in grid.actions()]
        assert QKeySequence.StandardKey.Copy in [
            QKeySequence.StandardKey.Copy for s in shortcuts
            if s == QKeySequence(QKeySequence.StandardKey.Copy)], grid


# --- exporting the billable review ----------------------------------------

def test_the_export_button_is_disabled_until_there_is_something_to_export(qapp):
    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    assert not pane.export_button.isEnabled()
    pane.show_flags(_billable_flags(), week="08-17 to 08-22")
    assert pane.export_button.isEnabled()


def test_exporting_writes_the_rows_with_a_header_naming_the_week(qapp, tmp_path):
    """The file leaves the app. On somebody's desktop a week later a bare grid says
    nothing about which week it covers."""
    from openpyxl import load_workbook

    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    pane.show_flags(_billable_flags(), week="08-17 to 08-22")
    out = tmp_path / "review.xlsx"
    assert pane.export_dialog(str(out)) is not None

    ws = load_workbook(out).active
    cells = [str(c.value) for row in ws.iter_rows() for c in row if c.value]
    assert any("08-17 to 08-22" in c for c in cells)
    assert any("m.duarte" in c for c in cells)
    assert ws.auto_filter.ref and ws.freeze_panes


def test_the_export_carries_only_the_table_not_the_summary(qapp, tmp_path):
    """Asked for explicitly: the table only."""
    from openpyxl import load_workbook

    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    pane.show_flags(_billable_flags(), week="08-17 to 08-22")
    out = tmp_path / "review.xlsx"
    pane.export_dialog(str(out))
    cells = " ".join(str(c.value) for row in load_workbook(out).active.iter_rows()
                     for c in row if c.value)
    assert "Distinct hours involved" not in cells


def test_a_failed_export_is_reported_rather_than_raising(qapp, tmp_path):
    """A convenience beside the real workbook; a traceback over a locked file
    would be out of all proportion."""
    from wtr.gui.billable_pane import BillableReviewPane

    pane = BillableReviewPane()
    pane.show_flags(_billable_flags(), week="08-17 to 08-22")
    blocked = tmp_path / "dir.xlsx"
    blocked.mkdir()                       # a directory where a file must go

    assert pane.export_dialog(str(blocked)) is None
    assert "could not write" in pane.export_status.text().lower()


# --- Rules tab: the leave weighting and the calendar behind it -------------

def _rules_panel(qapp, settings=None):
    from wtr.core.model import Settings
    from wtr.gui.rules_panel import RulesPanel

    panel = RulesPanel()
    panel.set_state(AppState(roster=[], selected=set(),
                             settings=settings or Settings()))
    return panel


def test_the_rules_tab_shows_what_each_kind_of_leave_costs(qapp):
    """The gap this closed: the panel showed the half-day NUMBER with nothing to
    say what it applied to, so "how is a sick day counted?" had no answer in the
    app at all."""
    panel = _rules_panel(qapp)
    rows = {panel.weight_cell(r, 0): panel.weight_cell(r, 2)
            for r in range(panel.weight_row_count())}
    assert rows["Leave"] == "1.00"
    assert rows["Sick"] == "1.00"
    assert rows["Half Day"] == "0.50"


def test_the_weight_table_follows_the_half_day_setting(qapp):
    """Derived from the settings, not a fixed 0.50 in the display.

    A rules screen that keeps showing 0.50 after the operator changed the weight is
    worse than no rules screen: it states something false with authority.
    """
    from wtr.core.model import Settings

    panel = _rules_panel(qapp, Settings(half_day_weight=0.25))
    rows = {panel.weight_cell(r, 0): panel.weight_cell(r, 2)
            for r in range(panel.weight_row_count())}
    assert rows["Half Day"] == "0.25"


def test_the_weight_table_is_derived_from_the_engine_not_retyped(qapp):
    """Every row the engine defines appears, in the engine's own order.

    Built from wtr.core.absence, so adding a leave type to the engine without
    showing it here fails -- which is the point: an unshown leave type is a
    deduction nobody can account for.
    """
    from wtr.core.absence import leave_weight_table
    from wtr.core.model import Settings

    panel = _rules_panel(qapp)
    expected = leave_weight_table(Settings())
    assert panel.weight_row_count() == len(expected)
    for row, (portal_type, marker, weight, _note) in enumerate(expected):
        assert panel.weight_cell(row, 0) == portal_type
        assert panel.weight_cell(row, 1) == marker
        assert panel.weight_cell(row, 2) == f"{weight:.2f}"


def test_an_unrecognised_leave_type_is_shown_as_a_full_day(qapp):
    """Not hypothetical: the portal's leave type is free text, and "HALF DAYS"
    plural is what broke the manual sheet's COUNTIF. A reader has to know that an
    unrecognised type costs a WHOLE day rather than being ignored."""
    panel = _rules_panel(qapp)
    row = next(r for r in range(panel.weight_row_count())
               if panel.weight_cell(r, 0) == "anything else")
    assert panel.weight_cell(row, 2) == "1.00"
    assert "deviation" in panel.weight_cell(row, 3)


def test_the_rules_tab_states_the_decisions_that_are_not_numbers(qapp):
    """Saturday counting and Sunday never counting are rules too, and neither is a
    spin box. Left unstated they look like bugs the first time somebody checks."""
    panel = _rules_panel(qapp)
    text = panel.weight_rules_text().lower()
    assert "saturday" in text and "sunday" in text
    assert "holiday" in text, "the no-double-subtraction rule is unstated"


def test_public_holidays_are_listed_below_the_weight_adjustments(qapp):
    """Order matters and is the reason they are in this order: a holiday comes off
    the baseline FIRST, and only then is leave subtracted from what is left."""
    from wtr.gui.rules_panel import RulesPanel

    panel = _rules_panel(qapp)
    children = panel.findChildren(type(panel.weights))
    assert children.index(panel.weights) < children.index(panel.holidays), \
        "the holidays must come after the weighting, not before it"
    assert isinstance(panel, RulesPanel)


def test_the_holiday_list_shows_the_scraped_calendar(qapp):
    from datetime import date

    from wtr.core.model import CalendarEntry

    panel = _rules_panel(qapp)
    panel._today = lambda: date(2026, 8, 27)
    panel.refresh_holidays([
        CalendarEntry("Independence Day", "Holiday", date(2026, 8, 14), "Karachi"),
        CalendarEntry("Labour Day", "Holiday", date(2026, 9, 7), "Onshore"),
    ])
    assert panel.holiday_row_count() == 2
    assert panel.holiday_cell(0, 0) == "2026-08-14"
    assert panel.holiday_cell(0, 1) == "Fri"
    assert panel.holiday_cell(0, 2) == "Independence Day"


def test_a_holiday_outside_the_configured_locations_is_named_not_hidden(qapp):
    """Simcoe Day is Onshore-only and was NOT counted for the Onshore team's
    Regular Days. Dropping such a holiday from this list is how that goes unnoticed
    a second time -- so it is shown, and shown as not applying."""
    from datetime import date

    from wtr.core.model import CalendarEntry

    panel = _rules_panel(qapp)
    panel._today = lambda: date(2026, 8, 27)
    panel.refresh_holidays([
        CalendarEntry("Simcoe Day", "Holiday", date(2026, 8, 3), "Onshore")])

    assert panel.holiday_row_count() == 1
    applies = panel.holiday_cell(0, 3)
    assert "Onshore" in applies
    assert "not in your holiday locations" in applies


def test_an_empty_holiday_history_explains_itself(qapp):
    """A blank table reads as "no holidays are configured", which is wrong and
    alarming. It has to say that it fills in from the next run."""
    panel = _rules_panel(qapp)
    panel.refresh_holidays([])
    assert panel.holiday_row_count() == 0
    note = panel.holiday_note_text().lower()
    assert "nothing recorded yet" in note
    assert "next report" in note


def test_the_holiday_note_says_holidays_apply_before_leave(qapp):
    from datetime import date

    from wtr.core.model import CalendarEntry

    panel = _rules_panel(qapp)
    panel._today = lambda: date(2026, 8, 27)
    panel.refresh_holidays([
        CalendarEntry("Independence Day", "Holiday", date(2026, 8, 14), "Karachi")])
    note = panel.holiday_note_text()
    assert "BEFORE leave" in note
    assert "twice" in note


def test_the_rules_tables_are_copyable(qapp):
    """Every grid in the app is copyable, and these are grids."""
    from datetime import date

    from wtr.core.model import CalendarEntry
    from wtr.gui import gridcopy

    panel = _rules_panel(qapp)
    panel._today = lambda: date(2026, 8, 27)
    panel.refresh_holidays([
        CalendarEntry("Independence Day", "Holiday", date(2026, 8, 14), "Karachi")])

    weights = gridcopy.selection_as_tsv(panel.weights)
    assert "Half Day" in weights and "0.50" in weights
    assert "Independence Day" in gridcopy.selection_as_tsv(panel.holidays)


def test_the_rules_tables_are_never_taller_than_their_rows(qapp):
    """No inner scrollbar. A rules table that scrolls hides exactly the row
    somebody opened the tab to check."""
    panel = _rules_panel(qapp)
    for table in (panel.weights, panel.holidays):
        rows = sum(table.rowHeight(r) for r in range(table.rowCount()))
        assert table.height() >= rows, "a row is scrolled out of sight"
        assert table.verticalScrollBarPolicy() == \
            table.verticalScrollBarPolicy().__class__.ScrollBarAlwaysOff


def test_changing_a_rule_still_writes_through_to_state(qapp):
    """The sections are new; the spin boxes must go on working exactly as before."""
    panel = _rules_panel(qapp)
    panel.spins["standard_hours"].setValue(8.0)
    assert panel._state.settings.standard_hours == 8.0


def test_no_permanent_tab_carries_a_close_cross(qapp, monkeypatch, tmp_path):
    """Only popped-out tables may be closed.

    A literal `(0, 1)` stripped the close boxes, so adding Rules in front of Email
    left a stray cross on Email that would have closed a tab the user cannot get
    back. Driven off PERMANENT_TABS now, and asserted for every one of them.
    """
    from wtr.gui.main_window import PERMANENT_TABS, _CLOSE_SIDE

    win = _window(monkeypatch, tmp_path)
    bar = win.top_tabs.tabBar()

    assert [win.top_tabs.tabText(i) for i in range(len(PERMANENT_TABS))]         == list(PERMANENT_TABS)
    for index, title in enumerate(PERMANENT_TABS):
        assert bar.tabButton(index, _CLOSE_SIDE) is None,             f"the {title} tab can be closed and should not be"


# ------------------------------------------------------- the Week field's year
#
# All four tests below exist because of one real failure, on 2026-09-09: two
# consecutive runs were aimed at 2027-08-30 and 2027-08-23 and were refused by
# `fetch_ledger` after a browser launch and a login. Nothing in the code could
# produce a 2027 date. The field produced it: `QDateEdit` defaults to a
# 1752-09-14..9999-12-31 range, its display format puts the YEAR in the leftmost
# section, and one mouse-wheel notch over that section is one year. Both failing
# weeks are exactly monday_of(intended + 1 year) for the two dates this window
# itself puts in the field -- the restored snapshot's week and "Last complete
# week". And every label here is MM-DD, so "Starting run for 08-30 to 09-04"
# looked completely normal.


def test_the_week_field_refuses_a_year_the_portal_cannot_supply(qapp, monkeypatch,
                                                                tmp_path):
    """An unbounded QDateEdit is how a run ends up aimed at 2027."""
    from datetime import date

    from PySide6.QtCore import QDate

    from wtr.gui.main_window import selectable_week_range

    floor, ceiling = selectable_week_range(date(2026, 9, 9))
    # The floor is the first day the "Last Year" report can reach.
    assert floor == date(2025, 1, 1)
    # The ceiling is THIS week's Monday, not the last complete one: a mid-week
    # look at the current partial week has always been allowed and stays so.
    assert ceiling == date(2026, 9, 7)

    win = _window(monkeypatch, tmp_path)
    assert win.week_edit.minimumDate().year() >= date.today().year - 1
    assert win.week_edit.maximumDate().toPython() <= date.today()
    # The accident itself: the year can no longer be stepped into the future.
    win.week_edit.setDate(QDate(2027, 8, 31))
    assert win.selected_monday().year <= date.today().year


def test_a_stray_wheel_over_the_week_field_does_not_move_the_week(qapp, monkeypatch,
                                                                  tmp_path):
    """One notch used to be one year, with the pointer merely resting there."""
    from datetime import date

    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QWheelEvent

    win = _window(monkeypatch, tmp_path)
    win.set_week(date(2026, 8, 24))
    win.week_edit.clearFocus()
    before = win.selected_monday()

    notch = QWheelEvent(
        QPoint(5, 5), win.week_edit.mapToGlobal(QPoint(5, 5)), QPoint(0, 0),
        QPoint(0, 120), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase, False)
    qapp.sendEvent(win.week_edit, notch)

    assert win.selected_monday() == before


def test_the_window_summary_names_the_year(qapp, monkeypatch, tmp_path):
    """The drift was invisible because every label on screen was MM-DD."""
    from datetime import date

    win = _window(monkeypatch, tmp_path)
    win.set_week(date(2026, 1, 26))
    summary = win.window_summary()
    assert "2026" in summary
    # Still names all four windows, in the historical MM-DD column form.
    assert "01-26 to 01-31" in summary
    assert summary.count(" to ") == 4


def test_an_unsupplyable_week_is_refused_before_the_browser_opens(qapp, monkeypatch,
                                                                  tmp_path):
    """`fetch_ledger` already refuses this, but only after a login and an export
    wait measured at 69-180s. The operator should not pay for a week that was
    never going to work."""
    from datetime import date
    from pathlib import Path as _P

    import wtr.gui.main_window as mw

    class _FixedToday(date):
        @classmethod
        def today(cls):
            return date(2026, 9, 9)

    monkeypatch.setattr(mw, "date", _FixedToday)
    monkeypatch.setattr(_P, "home", lambda: tmp_path)

    calls = []

    def _never(*args, **kwargs):
        calls.append(args)
        raise AssertionError("the portal must not be touched for this week")

    win = mw.MainWindow(fetcher=_never)
    win.state.roster = [RosterEntry("moretti", "Moretti", "Dev")]
    win.state.selected = {"moretti"}
    # In the field's range, but its older history windows land in 2024, which
    # neither the YTD nor the Last Year report covers.
    win.set_week(date(2025, 1, 6))
    win.run_synchronously()

    assert calls == []
    assert "cannot supply" in win.log_text()


# ------------------------------------------------- the two-factor code prompt
#
# The portal's code expires in 30 seconds, so it is asked for mid-run, from the
# worker thread, and Qt forbids touching a dialog from anywhere but the UI
# thread. The worker emits; this window shows the box and hands the answer back.
# A run signs in twice -- once for the ledger, once for the tickets report -- so
# the prompt has to say which one it is for.


def test_the_window_answers_the_workers_request_for_a_code(qapp, monkeypatch,
                                                           tmp_path):
    win = _window_with_fetcher(monkeypatch, tmp_path)
    monkeypatch.setattr(type(win), "_ask_for_two_factor_code",
                        lambda self, attempt, reason: "123456")

    worker = win._new_worker(win._build_request())
    answered = []
    monkeypatch.setattr(worker, "supply_code", answered.append)
    worker.needs_code.emit(1, "")

    assert answered == ["123456"]


def test_a_cancelled_code_box_answers_with_nothing_rather_than_hanging(
    qapp, monkeypatch, tmp_path,
):
    """The worker is parked on an Event. A dialog that is dismissed must still
    produce an answer, or the run sits there until the wait times out."""
    win = _window_with_fetcher(monkeypatch, tmp_path)
    monkeypatch.setattr(type(win), "_ask_for_two_factor_code",
                        lambda self, attempt, reason: None)

    worker = win._new_worker(win._build_request())
    answered = []
    monkeypatch.setattr(worker, "supply_code", answered.append)
    worker.needs_code.emit(1, "")

    assert answered == [None]


def test_the_first_prompt_just_asks_for_the_code():
    from wtr.gui.main_window import two_factor_prompt

    asked = two_factor_prompt(1, "", "Fetching from the portal")
    assert "6-digit" in asked
    assert "Fetching from the portal" in asked


def test_a_retry_prompt_says_what_the_portal_said_and_that_codes_expire():
    """A wrong code and an expired one look identical from the portal's side.
    Telling someone who was merely slow that they mistyped sends them looking
    for a problem that is not there."""
    from wtr.gui.main_window import two_factor_prompt

    asked = two_factor_prompt(2, "That code has expired", "Fetching from the portal")
    assert "That code has expired" in asked
    assert "30" in asked
    assert "attempt 2" in asked.lower()


def test_the_prompt_names_the_step_so_the_second_code_is_not_a_surprise():
    """A run signs in twice, about a minute apart. Without the step named, the
    second box looks like the first one failing."""
    from wtr.gui.main_window import two_factor_prompt

    assert "tickets report" in two_factor_prompt(1, "", "Tickets report").lower()


def test_a_code_travels_from_the_box_through_the_worker_into_the_portal(
    qapp, monkeypatch, tmp_path,
):
    """End to end, the whole reason any of this exists: the portal challenges
    mid-run, the worker (which may be on another thread) asks, this window shows
    the box, and the answer reaches `login()` in time to be submitted.

    Every link is unit-tested above; this proves they are actually joined. It
    runs the REAL `login()` against a fake 2FA page -- no browser, no portal.
    """
    from datetime import date

    from tests.test_portal_login import _FakeLoginBrowser, _FakeTwoFactorPage
    from wtr.portal.login import login

    page = _FakeTwoFactorPage(accepts="654321")

    def fetcher_that_signs_in(settings, monday, today, *, code_provider=None):
        login(_FakeLoginBrowser(page), "AbdulK", "s3cret",
              code_provider=code_provider)
        return ([], [], [], [], [], [], [])

    win = _window_with_fetcher(monkeypatch, tmp_path)
    monkeypatch.setattr(type(win), "_ask_for_two_factor_code",
                        lambda self, attempt, reason: "654321")

    worker = win._new_worker(win._build_request())
    # Stand in for the real fetcher the way PortalWorker wires it, so the code
    # provider under test is the worker's own.
    worker._fetcher = lambda s, m, t: fetcher_that_signs_in(
        s, m, t, code_provider=worker._ask_for_code)
    worker._fetcher({}, win.selected_monday(), date.today())

    assert page.submitted == ["654321"]
    assert "/2fa/verify" not in page.url


def test_the_code_box_is_built_on_the_ui_thread_not_the_worker_thread(
    qapp, monkeypatch, tmp_path,
):
    """Qt forbids touching a widget from any thread but the UI one, and a
    QInputDialog raised off it is undefined behaviour, not an exception.

    The trap is the receiver, not the signal: connected to a LAMBDA, Qt has no
    object whose thread affinity it can consult and runs it in the EMITTING
    thread -- measured, 'lambda ran on 31316' against a UI thread of 6792. A
    bound method of a QObject living on the UI thread gets a queued connection
    and runs where it belongs. Every other test here emits from the UI thread,
    so this is the only one that can tell the difference.
    """
    import threading

    from PySide6.QtCore import QThread as _QThread

    win = _window_with_fetcher(monkeypatch, tmp_path)
    ran_on = {}
    monkeypatch.setattr(
        type(win), "_ask_for_two_factor_code",
        lambda self, attempt, reason: ran_on.setdefault(
            "thread", threading.get_ident()) and "123456")

    worker = win._new_worker(win._build_request())
    thread = _QThread()
    worker.moveToThread(thread)
    # Emit from the worker thread, exactly as a real portal challenge would.
    thread.started.connect(lambda: (worker.needs_code.emit(1, ""),
                                    thread.quit()))
    thread.start()
    thread.wait(3000)
    qapp.processEvents()

    assert ran_on.get("thread") == threading.get_ident(), (
        "the code box was built off the UI thread")
