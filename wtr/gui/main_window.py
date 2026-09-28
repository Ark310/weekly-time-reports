"""The single Contoso-branded window that assembles everything.

Two errors must never escape as a traceback, because both are ordinary rather
than exotic:

* `RosterFileUnreadable` on startup — the roster holds hand-curated departments,
  exclusions and aliases, and continuing would overwrite it on the next save.
* `WorkbookLocked` on Save — the target is open in Excel, or the OneDrive folder
  is mid-sync. Its message is already actionable, so it is shown as-is and Save
  stays enabled so the user can close Excel and press it again.

Save is disabled until a report exists: saving beforehand would write an empty
workbook over last week's good one.
"""
from __future__ import annotations

import traceback
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QThread
from PySide6.QtGui import QAction, QPixmap
from PySide6.QtWidgets import (
    QDateEdit, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMainWindow, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
    QSizePolicy, QSplitter, QTabBar, QTabWidget, QVBoxLayout, QWidget,
)

from wtr import __version__
from wtr.cli import output_path, resolve_monday
from wtr.core.calendar import monday_of, prior_windows, week_label, week_window
from wtr.gui import assets, palette
from wtr.gui.gridcopy import enable_copy
from wtr.gui.billable_pane import BillableReviewPane
from wtr.gui.departments import DepartmentsPane
from wtr.gui.email_panel import EmailPanel
from wtr.gui.preview import PreviewPane
from wtr.gui.roster_editor import RosterEditor
from wtr.gui.rules_panel import RulesPanel
from wtr.gui.selection_tree import SelectionTree
from wtr.gui.state import AppState
from wtr.gui.worker import PortalWorker, RunRequest
from wtr.report.excel_writer import WorkbookLocked
from wtr.store.config import load as load_config
from wtr.store.roster import RosterFileUnreadable

WINDOW_TITLE = "Contoso — Weekly Time Ledger"
# The logo already reads "Contoso Group", so repeating "Contoso" beside it is
# redundant. The window title keeps the full name for the taskbar, where there is
# no logo to provide the context.
HEADER_TEXT = "Weekly Time Ledger"
LOGO_HEIGHT = 34            # the supplied logo is 298x70; scale by height

# Which side of a tab carries its close button. Qt puts it on the right on
# Windows; asking for the enum rather than hard-coding 1 keeps this correct if
# the style ever differs.
_CLOSE_SIDE = QTabBar.ButtonPosition.RightSide


PERMANENT_TABS: tuple[str, ...] = ("Home", "Rules", "Email")


class WeekEdit(QDateEdit):
    """A QDateEdit that ignores the wheel unless it has been clicked into.

    On 2026-09-09 two runs went out aimed at 2027-08-30 and 2027-08-23. Nothing
    in this codebase can produce a 2027 date; the field did. Its display format
    puts the year in the LEFTMOST section, so that is the section the caret sits
    on, and one wheel notch there is one whole year. Both bad weeks are exactly
    monday_of(intended + 1 year) for the two dates this window itself writes
    into the field. The pointer only has to be resting here while the operator
    scrolls the log or the member list.

    Focus-gating rather than blocking outright: deliberate wheel adjustment of a
    focused spin-style widget is ordinary Qt behaviour, and the accident is
    specifically the unfocused case.
    """

    def wheelEvent(self, event) -> None:
        if not self.hasFocus():
            event.ignore()
            return
        super().wheelEvent(event)


# A run signs in TWICE -- the time ledger first, then a separate session for the
# tickets report -- so it asks for two codes about a minute apart. Naming the
# round is the difference between "the second box" and "the first one failed".
SIGN_IN_STEPS = ("Time ledger", "Tickets report")


def two_factor_prompt(attempt: int, reason: str, step: str = "") -> str:
    """What the code box says.

    A retry names what the PORTAL said, not a guess. A wrong code and an expired
    one are the same observation from the portal's side, so a prompt without its
    own words sends someone who was merely slow hunting for a typo.
    """
    where = f" ({step})" if step else ""
    if attempt <= 1:
        return f"Enter the 6-digit code from your authenticator app{where}."
    return (f"That code was not accepted (attempt {attempt}): {reason}.\n"
            f"Codes expire after 30 seconds - enter the newest one your "
            f"authenticator shows{where}.")


def selectable_week_range(today: date) -> tuple[date, date]:
    """The dates the Week field will accept: (floor, ceiling).

    The floor is the first day of the year the portal's "Last Year" report
    covers -- nothing older can be fetched at all. The ceiling is THIS week's
    Monday rather than the last complete one, because a mid-week look at the
    current partial week has always been possible and is not what broke.

    This bounds the field; it does not replace `coverage_refusal`. Early January
    still has history windows in a year the portal cannot reach, and that case
    is caught by the pre-flight check and again inside `fetch_ledger`.
    """
    return date(today.year - 1, 1, 1), monday_of(today)


class MainWindow(QMainWindow):
    def __init__(self, parent: QWidget | None = None, *, fetcher=None,
                 ticket_fetcher=None) -> None:
        """`fetcher` is a seam, mirroring `wtr.cli.run(fetcher=...)`.

        Without it the Run path could only be exercised against the live portal,
        so the one flow the whole window exists for went untested.
        """
        super().__init__(parent)
        self._fetcher = fetcher
        self._ticket_fetcher = ticket_fetcher
        # Which sign-in of this run is being challenged. Counted rather than
        # reported by the worker: the rounds always run ledger-then-tickets, and
        # a fresh `attempt == 1` is exactly what starts a new one.
        self._signin_round = 0
        self.setWindowTitle(WINDOW_TITLE)
        self.setStyleSheet(palette.stylesheet())

        self._result = None
        self._table_tabs: dict[str, QWidget] = {}
        self._thread: QThread | None = None
        self._worker: PortalWorker | None = None
        self._config = load_config()
        self._roster_error: str | None = None

        try:
            self.state = AppState.load()
        except RosterFileUnreadable as exc:
            # Loud, but not a traceback. Continuing would overwrite the file on
            # the next save, so start from the seed and refuse to save until the
            # user has dealt with it.
            self._roster_error = str(exc)
            self.state = AppState(roster=[], selected=set(),
                                  settings=AppState._load_settings())

        self._build_ui()
        self.set_week(resolve_monday(None, date.today()))
        self._restore_last_run()
        if self._roster_error:
            self._log(f"Roster file unreadable: {self._roster_error}")
            QMessageBox.warning(self, "Roster file unreadable", self._roster_error)

    # --------------------------------------------------------------------- UI

    def _build_ui(self) -> None:
        logo_file = assets.logo_path()

        self.logo = QLabel()
        self.logo.setObjectName("logoLabel")
        # Hug the pixmap. A label left free to expand was the dead white space
        # beside the logo -- it was the label stretching, not a margin.
        self.logo.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        if logo_file is not None:
            pixmap = QPixmap(str(logo_file)).scaledToHeight(
                LOGO_HEIGHT, Qt.TransformationMode.SmoothTransformation)
            self.logo.setPixmap(pixmap)
            self.logo.setFixedSize(pixmap.size())

        # With the logo present it already reads "Contoso Group", so repeating it
        # is redundant. Without the logo the title is the ONLY thing naming the
        # company, so it carries the full name -- a fallback that silently drops
        # the company name is a worse fallback.
        self.title = QLabel(HEADER_TEXT if logo_file is not None else WINDOW_TITLE)
        self.title.setObjectName("headerTitle")
        self.subtitle = QLabel(f"v{__version__}")
        self.subtitle.setObjectName("headerSubtitle")

        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(0)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)

        header = QWidget()
        header.setObjectName("header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 8, 14, 8)
        header_layout.setSpacing(14)
        if logo_file is not None:
            header_layout.addWidget(self.logo)
        header_layout.addLayout(titles)
        header_layout.addStretch(1)

        self.week_edit = WeekEdit()
        self.week_edit.setCalendarPopup(True)
        # Bounded so the year cannot be stepped or typed into a range the portal
        # has never heard of. Qt clamps to this, and the calendar popup greys the
        # rest out, so the impossible week is unreachable rather than merely
        # refused later.
        floor, ceiling = selectable_week_range(date.today())
        self.week_edit.setDateRange(QDate(floor.year, floor.month, floor.day),
                                    QDate(ceiling.year, ceiling.month, ceiling.day))
        self.week_edit.dateChanged.connect(self._on_week_changed)
        self.last_week_button = QPushButton("Last complete week")
        self.last_week_button.clicked.connect(
            lambda: self.set_week(resolve_monday(None, date.today())))
        self.window_label = QLabel()
        self.run_button = QPushButton("Run report")
        self.run_button.setObjectName("primaryButton")
        self.run_button.clicked.connect(self.start_run)

        # Real buttons, not just menu items: the File menu was the only route to
        # Save and Email, which is not something anyone finds.
        self.save_button = QPushButton("Save Excel")
        self.save_button.clicked.connect(self.save_workbook)
        self.save_pdf_button = QPushButton("Save PDF")
        self.save_pdf_button.clicked.connect(self.save_pdf)
        self.email_button = QPushButton("Email report")
        self.email_button.clicked.connect(self.email_report)
        for button in (self.save_button, self.save_pdf_button, self.email_button):
            button.setEnabled(False)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Week:"))
        controls.addWidget(self.week_edit)
        controls.addWidget(self.last_week_button)
        controls.addWidget(self.window_label, 1)
        controls.addWidget(self.run_button)
        controls.addWidget(self.save_button)
        controls.addWidget(self.save_pdf_button)
        controls.addWidget(self.email_button)

        self.selection_tree = SelectionTree()
        self.roster_editor = RosterEditor()
        self.rules_panel = RulesPanel()
        self.preview = PreviewPane()
        self.departments = DepartmentsPane()
        for pane in (self.selection_tree, self.roster_editor, self.rules_panel,
                     self.preview):
            pane.set_state(self.state)

        self.billable = BillableReviewPane()

        self.results = QTabWidget()
        self.results.addTab(self.preview, "Members")
        self.results.addTab(self.departments, "Departments")
        self.results.addTab(self.billable, "Billable review")

        # Pop a table into its own full-window tab. The results pane shares width
        # with the config panes, so a wide table is cramped there however much it
        # is resized -- this gives the whole window over to one table.
        # Just the table's name. "Open Members in a tab" was elided to
        # "en Members in a" at any realistic window width -- a button that cannot
        # show its own label tells you nothing, and the row already says
        # "Focus a table:" immediately to their left.
        self.popout_members = QPushButton("Members")
        self.popout_departments = QPushButton("Departments")
        self.popout_deviations = QPushButton("Deviations")
        self.popout_billable = QPushButton("Billable review")
        self.popout_members.clicked.connect(lambda: self.open_table_tab("members"))
        self.popout_departments.clicked.connect(
            lambda: self.open_table_tab("departments"))
        self.popout_deviations.clicked.connect(
            lambda: self.open_table_tab("deviations"))
        self.popout_billable.clicked.connect(
            lambda: self.open_table_tab("billable"))
        for button in (self.popout_members, self.popout_departments,
                       self.popout_deviations, self.popout_billable):
            button.setEnabled(False)
            # Never shrink below the label. Qt will happily elide a button's text
            # to fit a cramped layout, which is how the previous labels vanished.
            button.setMinimumWidth(button.sizeHint().width())

        popouts = QHBoxLayout()
        popouts.setSpacing(8)
        focus_label = QLabel("Focus a table:")
        focus_label.setObjectName("fieldLabel")
        popouts.addWidget(focus_label)
        popouts.addWidget(self.popout_members)
        popouts.addWidget(self.popout_departments)
        popouts.addWidget(self.popout_deviations)
        popouts.addWidget(self.popout_billable)
        popouts.addStretch(1)

        results_holder = QWidget()
        results_layout = QVBoxLayout(results_holder)
        results_layout.setContentsMargins(0, 0, 0, 0)
        results_layout.addLayout(popouts)
        results_layout.addWidget(self.results, 1)

        self.tabs = QTabWidget()
        self.tabs.addTab(self.selection_tree, "People")
        self.tabs.addTab(self.roster_editor, "Roster")
        self.email_panel = EmailPanel()
        self.email_panel.set_config(self._config)
        self.email_panel.settings_changed.connect(self._on_email_settings_changed)
        self.email_panel.send_requested.connect(self.email_report)

        # Rules is NOT in this pane. It is reference material -- three tables
        # and their explanations -- and this column is about 590px wide, so
        # everything below the first two spin boxes sat under the fold. It is a
        # top-level tab instead, where it gets the whole window. People and
        # Roster stay here because they are what you touch to set up a run.

        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.progress = QProgressBar()
        self.progress.setRange(0, 4)
        # Hidden while idle. A full orange bar reading "100%" spanning the window
        # is the most prominent thing on screen and says nothing -- and on a fresh
        # launch that restored a cached report, a 100% bar for a run that never
        # happened in this session is actively misleading.
        self.progress.setVisible(False)

        # Roster and selection had NO way to persist: AppState.save() existed and
        # nothing ever called it, so every department edit and every tick was lost
        # on exit and had to be redone from scratch each session.
        self.save_roster_button = QPushButton("Save roster && selection")
        self.save_roster_button.setToolTip(
            "Write the roster, who is selected, and the rules to "
            "~/.contoso/. Saved automatically when you close the app too.")
        self.save_roster_button.clicked.connect(self.save_roster)
        self.roster_status = QLabel("")
        self.roster_status.setObjectName("headerSubtitle")
        self._roster_dirty = False
        # Every pane that can change what gets saved marks it dirty.
        self.selection_tree.selection_changed.connect(self._mark_roster_dirty)
        self.roster_editor.roster_changed.connect(self._mark_roster_dirty)

        save_row = QHBoxLayout()
        save_row.addWidget(self.save_roster_button)
        save_row.addWidget(self.roster_status, 1)

        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self.tabs)
        left_layout.addLayout(save_row)
        split.addWidget(left)
        split.addWidget(results_holder)
        split.setStretchFactor(1, 3)
        # Neither side may be dragged shut: a collapsed results pane hides the
        # report, a collapsed left pane hides who is in it.
        split.setChildrenCollapsible(False)
        left.setMinimumWidth(280)
        results_holder.setMinimumWidth(420)
        # Explicit initial proportions. setChildrenCollapsible(False) stops a DRAG
        # from closing a pane but does not govern the first layout, and without
        # this one pane came back zero-width at the window's minimum size -- the
        # results pane vanishing entirely at small sizes.
        split.setSizes([340, 900])
        self.main_splitter = split

        home = QWidget()
        home_layout = QVBoxLayout(home)
        home_layout.setContentsMargins(0, 0, 0, 0)
        home_layout.addLayout(controls)
        home_layout.addWidget(split, 1)
        home_layout.addWidget(self.progress)
        home_layout.addWidget(self.log)

        # Top level: Home holds everything, Email is its own tab so it cannot be
        # clipped off the end of a narrow tab bar the way it was, and popped-out
        # tables are appended here as closable tabs.
        # The tabs that are always there. Popped-out tables are appended after
        # them and are closable; these are not. Named rather than counted so a
        # fourth permanent tab does not silently break every 'is a table open'
        # check that happened to hardcode the number 2.
        self.top_tabs = QTabWidget()
        self.top_tabs.setDocumentMode(True)
        self.top_tabs.setTabsClosable(True)
        self.top_tabs.tabCloseRequested.connect(self._on_top_tab_close)
        for title, pane in zip(PERMANENT_TABS,
                               (home, self.rules_panel, self.email_panel)):
            self.top_tabs.addTab(pane, title)
        for index in range(len(PERMANENT_TABS)):
            # Only popped-out tables get a close box. Driven off PERMANENT_TABS
            # rather than a literal (0, 1), which is what left a stray close cross
            # on Email the moment Rules was added in front of it.
            self.top_tabs.tabBar().setTabButton(index, _CLOSE_SIDE, None)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(header)
        layout.addWidget(self.top_tabs, 1)
        self.setCentralWidget(central)

        # Below this the date controls and Run button start clipping into
        # uselessness, and the two splitter panes cannot both stay readable.
        self.setMinimumSize(1000, 640)

        self.save_action = QAction("Save workbook…", self)
        self.save_action.triggered.connect(self.save_workbook)
        self.save_pdf_action = QAction("Save PDF…", self)
        self.save_pdf_action.triggered.connect(self.save_pdf)
        self.email_action = QAction("Email the report…", self)
        self.email_action.triggered.connect(self.email_report)
        # All three stay disabled until a report exists: saving or emailing
        # beforehand would write an empty workbook over last week's, or send a
        # manager an attachment with nothing in it.
        for action in (self.save_action, self.save_pdf_action, self.email_action):
            action.setEnabled(False)
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.save_pdf_action)
        file_menu.addSeparator()
        file_menu.addAction(self.email_action)

    # ------------------------------------------------------------------ probes

    def header_text(self) -> str:
        """What the header shows. Falls back to styled text when no logo file
        is present, so the app runs before the user drops one in."""
        return self.title.text()

    def has_logo(self) -> bool:
        return not self.logo.pixmap().isNull()

    def log_text(self) -> str:
        return self.log.toPlainText()

    def window_summary(self) -> str:
        return self.window_label.text()

    # -------------------------------------------------------------- date range

    def set_week(self, monday: date) -> None:
        """Set the field, then label whatever it actually holds.

        Read back rather than trusting `monday`: the field is range-bounded, so
        Qt clamps a week outside it -- a restored snapshot older than the "Last
        Year" report, for instance. Labelling the requested week instead of the
        held one is how the summary would start disagreeing with the field, and
        a label that disagrees with the field is the whole bug this guards.
        """
        self.week_edit.blockSignals(True)
        self.week_edit.setDate(QDate(monday.year, monday.month, monday.day))
        self.week_edit.blockSignals(False)
        self._refresh_window_label(self.selected_monday())

    def selected_monday(self) -> date:
        qd = self.week_edit.date()
        return resolve_monday(f"{qd.year():04d}-{qd.month():02d}-{qd.day():02d}",
                              date.today())

    def _on_week_changed(self, _qdate: QDate) -> None:
        self._refresh_window_label(self.selected_monday())

    def _refresh_window_label(self, monday: date) -> None:
        """Name all four windows before running, so the user can see what will be
        pulled rather than discovering it in the output."""
        windows = [week_window(monday), *prior_windows(monday, count=3)]
        # The year is named because it used to be the one thing nothing showed.
        # `week_label` stays MM-DD -- it is the historical O/P/Q column heading
        # and the workbook filename, and neither may change shape.
        years = sorted({w[0].year for w in windows} | {w[-1].year for w in windows})
        span = str(years[0]) if len(years) == 1 else f"{years[0]}–{years[-1]}"
        self.window_label.setText(
            f"Pulling ({span}): " + "  ·  ".join(week_label(w) for w in windows))

    # -------------------------------------------------------------------- run

    def _unsupplyable_week(self, monday: date, today: date) -> str | None:
        """The portal's refusal for this week, asked BEFORE the browser opens.

        `fetch_ledger` raises the same message and remains the check that cannot
        be bypassed. Asking here as well only changes what the wait costs: the
        refusal used to arrive after a browser launch and a login, so the run
        looked like it had started and then blamed the portal.

        Imported inside the method to match the rest of this file: a top-level
        `wtr.portal` import would pull Playwright in just to open a window.
        """
        from wtr.portal.ledger import coverage_refusal

        return coverage_refusal(monday, today)

    def _new_worker(self, request) -> PortalWorker:
        """Build the worker and wire its two-factor prompt.

        Both run paths come through here on purpose. A worker whose `needs_code`
        is connected to nothing does not fail fast -- it parks for the full wait
        and then reports the code as cancelled, while this window sat there able
        to ask for one.
        """
        worker = PortalWorker(request, fetcher=self._fetcher,
                              ticket_fetcher=self._ticket_fetcher)
        # A BOUND METHOD of this window, never a lambda. Connected to a lambda,
        # Qt has no object whose thread affinity it can consult and runs it in
        # the EMITTING thread -- so the dialog would be built on the worker
        # thread, which is undefined behaviour rather than an exception. A bound
        # method of a QObject living on the UI thread gets a queued connection
        # and runs where widgets are legal. Measured both ways; see
        # test_the_code_box_is_built_on_the_ui_thread_not_the_worker_thread.
        self._worker = worker
        worker.needs_code.connect(self._on_needs_code)
        return worker

    def _on_needs_code(self, attempt: int, reason: str) -> None:
        """Answer the worker's request for a code. Always on the UI thread.

        The worker is parked on an Event until this replies, so every path out
        of here must call `supply_code` -- including the one where the worker
        has already gone, or the run would hang on a reply that never comes.
        """
        worker = self._worker
        if worker is None:
            return
        worker.supply_code(self._ask_for_two_factor_code(attempt, reason))

    def _ask_for_two_factor_code(self, attempt: int, reason: str) -> str | None:
        """Show the code box. Runs on the UI thread, where dialogs are legal.

        Returns None when dismissed, and that answer still has to be delivered:
        the worker is parked on an Event, so a cancelled box that returns nothing
        at all leaves it waiting for the full timeout.
        """
        if attempt <= 1:
            self._signin_round += 1
        round_ = min(max(self._signin_round, 1), len(SIGN_IN_STEPS))
        step = SIGN_IN_STEPS[round_ - 1]
        code, said_ok = QInputDialog.getText(
            self, "Two-factor verification",
            two_factor_prompt(attempt, reason, step),
            QLineEdit.EchoMode.Normal)
        if not said_ok:
            self._log("Two-factor code cancelled.")
            return None
        return code.strip()

    def start_run(self) -> None:
        ok, why = self.state.can_run()
        if not ok:
            QMessageBox.information(self, "Nothing to run", why)
            return
        request = self._build_request()
        monday = request.monday

        refusal = self._unsupplyable_week(monday, request.today)
        if refusal:
            self._log(f"Run failed: {refusal}")
            QMessageBox.critical(self, "Week not available", refusal)
            return

        self._signin_round = 0
        self.run_button.setEnabled(False)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self._log(f"Starting run for {week_label(week_window(monday))} "
                  f"(week of {monday.isoformat()})")

        self._thread = QThread(self)
        self._worker = self._new_worker(request)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._thread.start()

    def run_synchronously(self) -> None:
        """Run in-process, no QThread. For tests and for a future --headless mode.

        The threaded path exists so the UI never blocks; this shares the exact
        same worker, signals and handlers so a test exercises the real flow
        rather than a parallel imitation of it.
        """
        ok, why = self.state.can_run()
        if not ok:
            return
        request = self._build_request()
        refusal = self._unsupplyable_week(request.monday, request.today)
        if refusal:
            self._log(f"Run failed: {refusal}")
            return
        worker = self._new_worker(request)
        worker.progress.connect(self._on_progress)
        worker.finished.connect(self._on_finished)
        worker.failed.connect(self._on_failed)
        worker.run()

    # -------------------------------------------------------- last-run memory

    def _cache_run(self, result) -> None:
        """Remember this run so the next launch opens on it.

        A cache failure must never break a successful run -- the report is already
        written and on screen by this point -- so it is logged, not raised.
        """
        if getattr(result, "snapshot", None) is None:
            return
        from wtr.store.last_run import save_snapshot

        try:
            save_snapshot(**result.snapshot)
        except Exception as exc:                   # noqa: BLE001 - convenience only
            self._log(f"Could not cache this run: {type(exc).__name__}: {exc}")

    def _restore_last_run(self) -> None:
        """Show the last pulled report, if one was cached.

        Rebuilt through build_report from the stored inputs, so what is shown is
        what today's code computes from that week's data. Any failure is silent
        beyond a log line: the only cost is that the user presses Run.
        """
        from wtr.gui.worker import RunResult
        from wtr.store.last_run import load_snapshot, rebuild

        payload = load_snapshot()
        if payload is None:
            return
        try:
            report, records, monday, saved_at = rebuild(payload)
        except Exception as exc:                   # noqa: BLE001 - cache is optional
            self._log(f"Ignoring the cached report: {type(exc).__name__}: {exc}")
            return

        self.set_week(monday)
        self._result = RunResult(report=report, records=records,
                                 output_path=Path(), snapshot=None)
        self.preview.show_report(report)
        self.departments.show_report(report)
        for action in (self.save_action, self.save_pdf_action, self.email_action):
            action.setEnabled(True)
        for button in (self.save_button, self.save_pdf_button, self.email_button,
                       self.popout_members, self.popout_departments,
                       self.popout_deviations, self.popout_billable):
            button.setEnabled(True)
        self.email_panel.set_report_available(True)
        self._log(f"Showing the last report pulled ({saved_at}). "
                  f"Press Run report to refresh it from the portal.")

    # ------------------------------------------------------------ table tabs

    def open_table_tab(self, which: str) -> int | None:
        """Open one table in its own full-window tab, and focus it.

        Builds a FRESH pane over the same report rather than moving the existing
        widget out of Home -- moving it would leave a hole where the table was, and
        the next run would have to know which of two places to repaint.
        """
        if self._result is None:
            return None
        existing = self._table_tabs.get(which)
        if existing is not None:
            index = self.top_tabs.indexOf(existing)
            if index >= 0:
                self.top_tabs.setCurrentIndex(index)
                return index

        report = self._result.report
        if which == "members":
            from wtr.gui.preview import PreviewPane
            pane = PreviewPane()
            pane.set_state(self.state)
            pane.show_report(report)
            title = "Members"
        elif which == "departments":
            from wtr.gui.departments import DepartmentsPane
            pane = DepartmentsPane()
            pane.show_report(report)
            title = "Departments"
        elif which == "deviations":
            pane = _DeviationsPane()
            pane.show_report(report)
            title = f"Deviations ({len(report.deviations)})"
        elif which == "billable":
            pane = BillableReviewPane()
            pane.show_flags(self._result.billable_flags,
                            self._result.billable_note,
                            week_label(self._result.report.window))
            title = f"Billable review ({len(self._result.billable_flags)})"
        else:
            raise ValueError(f"unknown table {which!r}")

        index = self.top_tabs.addTab(pane, title)
        self._table_tabs[which] = pane
        self._install_close_button(index, pane)
        self.top_tabs.setCurrentIndex(index)
        return index

    def _install_close_button(self, index: int, pane: QWidget) -> None:
        """Replace Qt's own close button with one we paint.

        Measured: the stock button exists and reports visible on the selected tab,
        but its icon is not drawn there -- so focusing a popped-out table made its
        only way of closing disappear. Owning the button also means it picks up this
        app's styling instead of the platform's.

        Closes by widget identity rather than by the index captured here: indices
        shift as soon as any earlier tab is closed, and a stale index would close
        somebody else's tab.
        """
        button = QPushButton("✕")
        button.setObjectName("tabClose")
        button.setFixedSize(18, 18)
        button.setToolTip("Close this tab")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda: self._close_tab_for(pane))
        self.top_tabs.tabBar().setTabButton(index, _CLOSE_SIDE, button)

    def _close_tab_for(self, pane: QWidget) -> None:
        index = self.top_tabs.indexOf(pane)
        if index >= 0:
            self._on_top_tab_close(index)

    def _on_top_tab_close(self, index: int) -> None:
        widget = self.top_tabs.widget(index)
        for key, pane in list(self._table_tabs.items()):
            if pane is widget:
                del self._table_tabs[key]
        self.top_tabs.removeTab(index)
        widget.deleteLater()

    def _refresh_table_tabs(self) -> None:
        """Repaint any popped-out table after a new run, so an open tab can never
        show last week's numbers beside this week's Home."""
        if self._result is None:
            return
        for key, pane in list(self._table_tabs.items()):
            if key == "billable":
                pane.show_flags(self._result.billable_flags,
                                self._result.billable_note,
                                week_label(self._result.report.window))
            else:
                pane.show_report(self._result.report)
            index = self.top_tabs.indexOf(pane)
            if index >= 0 and key == "deviations":
                self.top_tabs.setTabText(
                    index, f"Deviations ({len(self._result.report.deviations)})")

    def _build_request(self) -> RunRequest:
        """RunRequest.settings is the CONFIG DICT, not the Settings dataclass.

        The fetcher needs portal_url / username / headless and calls .get() on
        it; run_pipeline derives the calculation Settings from the same dict. An
        earlier version of this method passed self.state.settings, so every run
        died with "'Settings' object has no attribute 'get'" -- and nothing
        caught it, because start_run had no fetcher seam and the Run path was
        therefore never exercised by a test.

        The live rules are merged over the stored config so a change in the rules
        panel takes effect on the next run without having to save first.
        """
        return RunRequest(
            monday=self.selected_monday(), today=date.today(),
            settings={**self._config, **self.state.settings_fields()},
            roster=list(self.state.roster),
            selected=set(self.state.selected),
            output_root=Path(self._config.get("output_root") or Path.cwd()))

    def _on_progress(self, label: str, done: int, total: int) -> None:
        self.progress.setRange(0, max(total, 1))
        self.progress.setValue(done)
        self._log(f"[{done}/{total}] {label}")

    def _on_finished(self, result) -> None:
        self._result = result
        # Gone, not left at 100%. The pipeline's last progress emission is
        # "Writing the workbook", which arrives before the write completes, so the
        # bar would otherwise sit one step short forever and read as an unfinished
        # run; hiding it says "finished" without a bar that has to be interpreted.
        # The log's "Done." line carries the outcome.
        self.progress.setVisible(False)
        self.preview.show_report(result.report)
        self.departments.show_report(result.report)
        self.billable.show_flags(result.billable_flags, result.billable_note,
                                 week_label(result.report.window))
        # All three together: enabling only some of them left the File-menu
        # Email item greyed out forever while the Email tab's button worked,
        # which reads as a broken menu.
        for action in (self.save_action, self.save_pdf_action, self.email_action):
            action.setEnabled(True)
        for button in (self.save_button, self.save_pdf_button, self.email_button,
                       self.popout_members, self.popout_departments,
                       self.popout_deviations, self.popout_billable):
            button.setEnabled(True)
        self.email_panel.set_report_available(True)
        self._refresh_table_tabs()
        self._cache_run(result)
        self.run_button.setEnabled(True)
        self._log(f"Done. {len(result.report.deviations)} deviation(s) — review "
                  f"them before saving.")
        self._stop_thread()

    def _on_failed(self, message: str) -> None:
        self.run_button.setEnabled(True)
        # A part-filled bar left behind after a failure reads as a run still in
        # flight; the dialog and the log say what happened.
        self.progress.setVisible(False)
        self._log(f"Run failed: {message}")
        QMessageBox.critical(self, "Run failed", message)
        self._stop_thread()

    def _stop_thread(self) -> None:
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait()
            self._thread = None
            self._worker = None

    # ------------------------------------------------------------------- save

    def save_workbook(self) -> None:
        if self._result is None:
            return
        suggested = output_path(
            Path(self._config.get("output_root") or Path.cwd()),
            self._result.report.window)
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save workbook", str(suggested), "Excel workbook (*.xlsx)")
        if not chosen:
            return
        try:
            written = self._write(Path(chosen))
        except WorkbookLocked as exc:
            # Already actionable ("close it in Excel and retry"), and Save stays
            # enabled so the retry is one click away.
            self._log(f"Save blocked: {exc}")
            QMessageBox.warning(self, "Workbook is locked", str(exc))
            return
        except Exception:                          # noqa: BLE001 - surface it
            detail = traceback.format_exc(limit=3)
            self._log(f"Save failed:\n{detail}")
            QMessageBox.critical(self, "Save failed", detail)
            return
        self._log(f"Saved {written}")

    def _mark_roster_dirty(self) -> None:
        self._roster_dirty = True
        self.roster_status.setText("unsaved changes")

    def save_roster(self) -> bool:
        """Persist the roster, the selection and the rules. Returns True on success.

        Reports failure rather than swallowing it: silently failing to save is how
        the user comes back tomorrow to find the same work missing again.
        """
        try:
            self.state.save()
        except OSError as exc:
            self.roster_status.setText(f"could not save: {exc}")
            self._log(f"Saving the roster failed: {exc}")
            return False
        self._roster_dirty = False
        self.roster_status.setText(
            f"saved {datetime.now().strftime('%H:%M:%S')}")
        self._log(f"Saved the roster and selection "
                  f"({len(self.state.selected)} of {len(self.state.roster)} selected).")
        return True

    def closeEvent(self, event) -> None:
        """Save pending roster edits on the way out.

        The explicit button is the primary route, but forgetting it is exactly how
        the edits were being lost, and there is nothing to weigh up: the file holds
        the roster the user just curated. Failure must not block the close --
        save_roster() already reports it, and refusing to quit over a failed write
        would trap them in the app.
        """
        if self._roster_dirty:
            self.save_roster()
        super().closeEvent(event)

    def _on_email_settings_changed(self) -> None:
        """Persist the email settings as they are edited.

        Merged over what is already on disk so a rules-only or email-only edit
        cannot wipe the configured username, which is what the CLI needs to run.
        """
        from wtr.store.config import save as save_config

        save_config({**self._config})
        self._log("Email settings saved.")

    def save_pdf(self) -> None:
        if self._result is None:
            return
        from wtr.report.pdf_writer import PdfLocked, write_pdf

        suggested = output_path(
            Path(self._config.get("output_root") or Path.cwd()),
            self._result.report.window).with_suffix(".pdf")
        chosen, _ = QFileDialog.getSaveFileName(
            self, "Save PDF", str(suggested), "PDF document (*.pdf)")
        if not chosen:
            return
        try:
            written = write_pdf(self._result.report, Path(chosen))
        except PdfLocked as exc:
            self._log(f"Save blocked: {exc}")
            QMessageBox.warning(self, "PDF is locked", str(exc))
            return
        self._log(f"Saved {written}")

    def email_report(self) -> None:
        """Write both outputs to a temp folder and email them.

        Writes fresh copies rather than reusing whatever the user may have saved,
        so the attachments always match the report on screen.
        """
        if self._result is None:
            return
        recipients = self.email_panel.recipient_list()
        if not recipients:
            QMessageBox.information(
                self, "No recipients",
                "Add at least one recipient on the Email tab first.")
            return

        from tempfile import mkdtemp

        from wtr.core.calendar import week_label
        from wtr.notify.outlook import default_body, default_subject, send_report
        from wtr.report.pdf_writer import write_pdf

        report = self._result.report
        week = week_label(report.window)
        try:
            folder = Path(mkdtemp())
            workbook = self._write(folder / f"Contoso Time Ledger {week}.xlsx")
            pdf = write_pdf(report, folder / f"Contoso Time Ledger {week}.pdf")
            send_report(
                to=recipients,
                subject=self._config.get("email_subject")
                or default_subject(week, __version__),
                body=default_body(
                    week=week, members=len(report.members),
                    billable=report.billable_total,
                    nonbillable=report.nonbillable_total,
                    deviations=len(report.deviations)),
                attachments=[workbook, pdf],
                sender=self._config.get("email_sender") or None)
        except Exception as exc:                   # noqa: BLE001 - surface it
            self._log(f"Email failed: {type(exc).__name__}: {exc}")
            QMessageBox.critical(self, "Email failed", str(exc))
            return
        self._log(f"Emailed {week} to {', '.join(recipients)}")
        QMessageBox.information(
            self, "Sent", f"Emailed {week} to {len(recipients)} recipient(s).")

    def _write(self, target: Path) -> Path:
        from wtr.report.excel_writer import write_workbook
        return write_workbook(self._result.report, target,
                              raw_records=self._result.records)

    # -------------------------------------------------------------------- log

    def _log(self, message: str) -> None:
        """The log is copy/saveable, so it carries step names only — never a
        credential, which could otherwise be pasted into a ticket."""
        self.log.appendPlainText(message)


class _DeviationsPane(QWidget):
    """Deviations alone, filling the window.

    Exists because the deviation list is the widest table in the app -- a detail
    column of full sentences -- and it is the one the operator most needs to read
    properly before trusting a report.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from PySide6.QtWidgets import (
            QAbstractItemView, QHeaderView, QTableWidget,
        )

        self.heading = QLabel("No report yet.")
        self.heading.setObjectName("previewHeading")
        self.table = QTableWidget(0, 3)
        enable_copy(self.table)
        self.table.setHorizontalHeaderLabels(["Kind", "Subject", "Detail"])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setWordWrap(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(0, 230)
        self.table.setColumnWidth(1, 260)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)

        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addWidget(self.table, 1)

    def show_report(self, report) -> None:
        from PySide6.QtWidgets import QTableWidgetItem

        from wtr.core.calendar import week_label

        deviations = report.deviations
        self.heading.setText(
            f"{week_label(report.window)} — {len(deviations)} deviation(s). "
            f"Everything flagged is listed; nothing is truncated.")
        self.table.setRowCount(len(deviations))
        for row, deviation in enumerate(deviations):
            for column, text in enumerate(
                    (deviation.kind, deviation.subject, deviation.detail)):
                self.table.setItem(row, column, QTableWidgetItem(text))
        self.table.resizeRowsToContents()

    def row_count(self) -> int:
        return self.table.rowCount()
