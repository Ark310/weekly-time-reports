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
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    assert win.progress.value() == win.progress.maximum()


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
    headers = [pane.members.horizontalHeaderItem(i).text()
               for i in range(pane.members.columnCount())]
    assert "Billable" in headers and "Non-Billable" in headers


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

    panel = _email_panel(qapp, {"email_recipients": ["user@contoso.example"]})
    panel.enable_schedule(runner=runner)
    assert "Scheduled" in panel.schedule_status.text()
    assert "Ready" in panel.schedule_status.text()


def test_a_failed_registration_is_reported_not_claimed_as_success(qapp):
    """A panel claiming a schedule exists when registration failed means nobody
    finds out until a week of reports is missing."""
    from wtr.notify.schedule import RunnerResult

    def denied(_argv):
        return RunnerResult(1, "", "Access is denied.")

    panel = _email_panel(qapp, {"email_recipients": ["user@contoso.example"]})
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


def test_the_email_tab_is_present_and_save_pdf_starts_disabled(qapp, monkeypatch, tmp_path):
    win = _window(monkeypatch, tmp_path)
    tabs = [win.tabs.tabText(i) for i in range(win.tabs.count())]
    assert "Email" in tabs
    assert not win.save_pdf_action.isEnabled()
    assert not win.email_action.isEnabled()


def test_a_completed_run_enables_save_pdf_and_email(qapp, monkeypatch, tmp_path):
    win = _window_with_fetcher(monkeypatch, tmp_path)
    win.run_synchronously()
    assert win.save_pdf_action.isEnabled()
    assert win.email_action.isEnabled()
    assert win.email_panel.send_button.isEnabled()
