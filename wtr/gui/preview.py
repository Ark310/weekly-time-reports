"""The finished grid, the billable split, and every deviation — before any write.

This pane is the last line of defence. The live portal runs produced 94–111
deviations, including five people whose hours were silently excluded from every
department total. If it truncates or buries them, a wrong report ships with nobody
having seen the warning — so **no cap, ever**. The CLI prints only the first twenty
and says so; a window has room for all of them.

Flagged averages use the same pale-pink-fill / dark-red-text pair the workbook
applies, derived from `wtr/report/brand.py`, so a cell flagged here looks like the
cell the reader will open in Excel.

The department dropdown narrows the **view** only. It never changes `selected`,
because filtering what is on screen and filtering what the next run covers are two
different things, and conflating them would let someone email a report covering
people they had merely scrolled past.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel,
    QSizePolicy, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from wtr.core.calendar import week_label
from wtr.gui import palette

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from wtr.core.model import WeeklyReport
    from wtr.gui.state import AppState

NA = "N/A"
ALL_DEPARTMENTS = "All departments"


def _tint(item, background: str, foreground: str) -> None:
    item.setBackground(QBrush(QColor(background)))
    item.setForeground(QBrush(QColor(foreground)))

# (heading, initial pixel width). Names need room; numbers do not.
#
# The headings are the WORKBOOK'S OWN, word for word, and the newlines are there so
# they wrap to two lines instead of setting each column to the width of its sentence.
# Two things depend on the exact wording:
#   * The operator reads this grid and the sheet side by side. Different names for
#     the same figure is the kind of small mismatch that costs a phone call.
#   * Ctrl+C copies the header row too, and gridcopy flattens newlines back to
#     spaces -- so a paste into Excel arrives under the sheet's real headings.
# Probe helpers resolve a column by unique prefix, so `cell_text(row, "Average")`
# keeps working without repeating the whole sentence at every call site.
MEMBER_COLUMNS: tuple[tuple[str, int], ...] = (
    ("Member", 150),
    ("Department", 150),
    ("Grand\nTotal", 90),
    ("Total Work days\nthis week", 105),
    ("Approved Absent\ndays for the Week", 120),
    ("Expected Work Days\nfor the Week", 125),
    ("Expected Hours\nfor the Week", 110),
    ("Actual Hours put\nin this Week", 115),
    ("Difference", 90),
    ("Average Daily\nRecorded Hours", 115),
    ("Billable\nHours", 90),
    ("Non-Billable\nHours", 100),
    # The break falls where a SPACE belongs. Wrapping after the slash flattened
    # to "LateIn/ EarlyOut" on the clipboard, which no longer matched the
    # workbook heading it is supposed to be identical to.
    ("Number of LateIn/EarlyOut\nthis Week", 130),
)
# Flattened, for lookups and for anything that needs the real heading text.
MEMBER_COLUMN_NAMES: tuple[str, ...] = tuple(
    name.replace("\n", " ") for name, _ in MEMBER_COLUMNS)


def member_column_index(name: str) -> int:
    """Column index for `name`: an exact heading, or an unambiguous prefix of one.

    Raises rather than returning -1. A silent -1 indexes the LAST column in Python,
    so a mistyped name would quietly read Non-Billable Hours and the resulting test
    failure would point anywhere but here.
    """
    flat = name.replace("\n", " ")
    if flat in MEMBER_COLUMN_NAMES:
        return MEMBER_COLUMN_NAMES.index(flat)
    matches = [i for i, heading in enumerate(MEMBER_COLUMN_NAMES)
               if heading.startswith(flat)]
    if len(matches) == 1:
        return matches[0]
    raise KeyError(
        f"{name!r} matches {len(matches)} columns of {MEMBER_COLUMN_NAMES}")
DEVIATION_COLUMNS: tuple[tuple[str, int], ...] = (
    ("Kind", 200), ("Subject", 220), ("Detail", 700),
)


class SummaryBox(QFrame):
    """One labelled figure. Used for the billable / non-billable split."""

    def __init__(self, label: str, colour: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("summaryBox")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._caption = QLabel(label)
        self._caption.setObjectName("summaryCaption")
        self._value = QLabel("—")
        self._value.setObjectName("summaryValue")
        self._value.setStyleSheet(f"color: {colour}; font-size: 17px; font-weight: bold;")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(2)
        layout.addWidget(self._caption)
        layout.addWidget(self._value)

    def set_value(self, text: str) -> None:
        self._value.setText(text)

    def value_text(self) -> str:
        return self._value.text()


class PreviewPane(QWidget):
    """Member grid, billable split, department filter, and the deviation list."""

    department_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._report: WeeklyReport | None = None
        self._state: AppState | None = None
        self._applying = False

        self.heading = QLabel("No report yet — run a pull to see the preview.")
        self.heading.setObjectName("previewHeading")

        self.department_filter = QComboBox()
        self.department_filter.addItem(ALL_DEPARTMENTS)
        self.department_filter.setMinimumWidth(200)
        self.department_filter.currentTextChanged.connect(self._on_department_changed)

        filter_row = QHBoxLayout()
        filter_row.addWidget(self.heading, 1)
        filter_row.addWidget(QLabel("Department:"))
        filter_row.addWidget(self.department_filter)

        self.total_box = SummaryBox("Total hours", "#5a6070")
        self.billable_box = SummaryBox("Billable", palette.BRAND)
        self.nonbillable_box = SummaryBox("Non-billable", "#8a6a4a")
        boxes = QHBoxLayout()
        boxes.setSpacing(12)
        for box in (self.total_box, self.billable_box, self.nonbillable_box):
            box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            boxes.addWidget(box)

        self.members = _table(MEMBER_COLUMNS)
        self.deviations = _table(DEVIATION_COLUMNS)
        self.deviation_heading = QLabel("Deviations")
        self.deviation_heading.setObjectName("deviationHeading")

        self.splitter = QSplitter(Qt.Orientation.Vertical)
        upper, lower = QWidget(), QWidget()
        upper_layout, lower_layout = QVBoxLayout(upper), QVBoxLayout(lower)
        for layout in (upper_layout, lower_layout):
            layout.setContentsMargins(0, 0, 0, 0)
        upper_layout.addWidget(self.members)
        lower_layout.addWidget(self.deviation_heading)
        lower_layout.addWidget(self.deviations)
        self.splitter.addWidget(upper)
        self.splitter.addWidget(lower)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 1)
        # Neither pane may collapse to nothing: a hidden deviation panel hides the
        # warnings the panel exists for, and a hidden grid makes the window
        # pointless. Qt would otherwise happily let a drag close one entirely.
        self.splitter.setChildrenCollapsible(False)
        upper.setMinimumHeight(140)
        lower.setMinimumHeight(90)

        layout = QVBoxLayout(self)
        layout.addLayout(filter_row)
        layout.addLayout(boxes)
        layout.addWidget(self.splitter, 1)

    # ------------------------------------------------------------------ state

    def set_state(self, state: AppState) -> None:
        self._state = state

    def show_report(self, report: WeeklyReport) -> None:
        self._report = report
        self._refresh_departments(report)
        self.refresh()

    def refresh(self) -> None:
        """Repaint from the report and the current department filter."""
        report = self._report
        if report is None:
            return
        members = (self._state.visible_members(report) if self._state is not None
                   else list(report.members))
        threshold = (report.settings_used.red_threshold
                     if report.settings_used is not None else 7.0)

        scope = (self._state.view_department
                 if self._state is not None and self._state.view_department else None)
        self.heading.setText(
            f"{week_label(report.window)} — {len(members)} member(s)"
            + (f" in {scope}" if scope else
               f", {len(report.departments)} department(s)"))

        standard_hours = (report.settings_used.standard_hours
                          if report.settings_used is not None else 7.0)
        self._fill_members(members, threshold, standard_hours)
        self._fill_summary(members, report)
        self._fill_deviations(report)

    # ----------------------------------------------------------------- filling

    def _fill_members(self, members, threshold: float,
                      standard_hours: float = 7.0) -> None:

        red_below = threshold
        clean_from = standard_hours
        difference_column = member_column_index("Difference")
        self.members.setRowCount(len(members))
        for row, member in enumerate(members):
            average = member.average
            # The workbook's two tiers, and the same two edges: below the
            # red-flag threshold is red, between it and the standard day is amber.
            # One tier here and two in the sheet would mean the operator sees a
            # different set of names on screen than in the file they send on.
            short = average is not None and average < red_below
            close = average is not None and red_below <= average < clean_from
            values = (
                member.username, member.department,
                f"{member.grand_total:,.2f}", f"{member.regular_days:.2f}",
                f"{member.absent_days:.2f}", f"{member.days_reported:.2f}",
                f"{member.expected_hours:,.2f}", f"{member.actual_hours:,.2f}",
                # Signed, like column N: without the sign a surplus is
                # indistinguishable from a figure nothing was compared against.
                f"{member.difference:+,.2f}",
                # A fully absent member is N/A, never 0.00 -- a zero reads as
                # "logged nothing" and invites a wrong conversation about someone
                # who was on approved leave.
                NA if average is None else f"{average:.4f}",
                f"{member.billable_hours:,.2f}", f"{member.nonbillable_hours:,.2f}",
                # Blank at zero, matching the workbook and the PDF: a column of
                # noughts hides the handful of rows that carry something.
                str(member.late_count) if member.late_count else "",
            )
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column >= 2:
                    # Pass the flag, not int(): the int overload is deprecated
                    # in PySide6 6.11 and emitted 1,100+ warnings per suite run,
                    # which would mask a real one.
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                if short:
                    _tint(item, palette.RED_FLAG_BG, palette.RED_FLAG_FG)
                elif close:
                    _tint(item, palette.AMBER_FLAG_BG, palette.AMBER_FLAG_FG)
                # Independent of the average tiers: someone can be above the
                # threshold on a short week and still owe hours against it, and
                # that is exactly the pair the operator wanted working together.
                if column == difference_column and member.difference < 0 \
                        and not short:
                    _tint(item, palette.RED_FLAG_BG, palette.RED_FLAG_FG)
                self.members.setItem(row, column, item)

    def _fill_summary(self, members, report: WeeklyReport) -> None:
        billable = sum(m.billable_hours for m in members)
        nonbillable = sum(m.nonbillable_hours for m in members)
        total = billable + nonbillable
        share = (100.0 * billable / total) if total else 0.0
        self.total_box.set_value(f"{total:,.2f}")
        self.billable_box.set_value(f"{billable:,.2f}  ({share:.1f}%)")
        self.nonbillable_box.set_value(f"{nonbillable:,.2f}  ({100 - share:.1f}%)")

    def _fill_deviations(self, report: WeeklyReport) -> None:
        deviations = report.deviations
        self.deviation_heading.setText(f"Deviations ({len(deviations)})")
        # No cap. The live runs produced 94-111, including five people whose hours
        # were silently excluded -- truncating here would let a wrong report ship.
        self.deviations.setRowCount(len(deviations))
        for row, deviation in enumerate(deviations):
            for column, text in enumerate(
                    (deviation.kind, deviation.subject, deviation.detail)):
                self.deviations.setItem(row, column, QTableWidgetItem(text))

    # ------------------------------------------------------------------ filter

    def _refresh_departments(self, report: WeeklyReport) -> None:
        self._applying = True
        try:
            current = self.department_filter.currentText()
            self.department_filter.clear()
            self.department_filter.addItem(ALL_DEPARTMENTS)
            for dept in report.departments:
                self.department_filter.addItem(dept.name or "(no department)")
            index = self.department_filter.findText(current)
            self.department_filter.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self._applying = False

    def _on_department_changed(self, text: str) -> None:
        if self._applying or self._state is None:
            return
        self._state.set_view_department(None if text == ALL_DEPARTMENTS else text)
        self.refresh()
        self.department_changed.emit()

    # ------------------------------------------------------------------ probes

    def deviation_count(self) -> int:
        return self.deviations.rowCount()

    def member_count(self) -> int:
        return self.members.rowCount()

    def cell_text(self, row: int, column_name: str) -> str:
        item = self.members.item(row, member_column_index(column_name))
        return "" if item is None else item.text()

    def _tint_of(self, row: int, column_name: str) -> str:
        item = self.members.item(row, member_column_index(column_name))
        return "" if item is None else item.background().color().name().lower()

    def is_flagged(self, row: int) -> bool:
        """Red on the average: a real shortfall, not a near miss."""
        return self._tint_of(row, "Average Daily") == palette.RED_FLAG_BG

    def is_near_miss(self, row: int) -> bool:
        """Amber: at or above the red-flag threshold, but short of a standard day."""
        return self._tint_of(row, "Average Daily") == palette.AMBER_FLAG_BG

    def difference_is_flagged(self, row: int) -> bool:
        return self._tint_of(row, "Difference") == palette.RED_FLAG_BG


class _SlackTable(QTableWidget):
    """A table whose spare width goes to one content column.

    Qt's Stretch resize mode looked like the way to do this and is not: a Stretch
    section ignores its declared width entirely and *shrinks* when the columns do
    not fit. Measured at a 1400px window, the nine member columns need ~870px and
    the results pane offers ~950, so "Department" was handed 80px and its own
    header rendered as "partme" — while the line right below asked for a
    scrollbar instead of squashing, which a Stretch section silently prevents.

    Here the slack column never goes below its declared width; when the viewport
    cannot fit the declared widths, the horizontal scrollbar appears as intended.
    A column the user has dragged themselves is left alone from then on: a resize
    handler that overwrote hand-set widths would undo the resizing this pane exists
    to offer.
    """

    def __init__(self, columns: tuple[tuple[str, int], ...], slack: int,
                 parent: QWidget | None = None) -> None:
        super().__init__(0, len(columns), parent)
        self._widths = [width for _, width in columns]
        self._slack = slack
        self._user_resized = False
        self._applying = False
        for index, width in enumerate(self._widths):
            self.setColumnWidth(index, width)
        # Connected only after the declared widths are in place. Connected before,
        # those very calls arrive as sectionResized and mark the slack column
        # "user-resized" during construction, after which it is never managed
        # again -- which is precisely the bug that made it stay at 170px.
        self.horizontalHeader().sectionResized.connect(self._on_section_resized)

    def _on_section_resized(self, index: int, _old: int, _new: int) -> None:
        if index == self._slack and not self._applying:
            self._user_resized = True       # theirs now; stop managing it

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._apply_slack()

    def _apply_slack(self) -> None:
        if self._user_resized:
            return
        declared = sum(self._widths)
        target = self._widths[self._slack] + max(
            0, self.viewport().width() - declared)
        if self.columnWidth(self._slack) == target:
            return
        self._applying = True
        try:
            self.setColumnWidth(self._slack, target)
        finally:
            self._applying = False


def _table(columns: tuple[tuple[str, int], ...]) -> QTableWidget:
    slack_index = next(
        (i for i, (name, _) in enumerate(columns) if name in ("Department", "Detail")),
        len(columns) - 1)
    table = _SlackTable(columns, slack_index)
    table.setHorizontalHeaderLabels([name for name, _ in columns])
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setAlternatingRowColors(True)
    table.verticalHeader().setVisible(False)

    header = table.horizontalHeader()
    # Interactive so the user can widen a column to read it. The previous
    # Stretch-everything behaviour squashed the member name into unreadability on
    # a narrow window, which is the complaint this fixes.
    header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    # The declared widths are applied by _SlackTable.__init__, before it starts
    # listening for resizes -- setting them here would look like the user's doing.
    # A CONTENT column absorbs the slack, not the last numeric one:
    # setStretchLastSection(True) gave "Non-Billable" a ~480px empty band on a
    # wide window while "Department" stayed squeezed and wrapped onto two lines.
    # _SlackTable does the distributing -- see its docstring for why Qt's own
    # Stretch mode cannot.
    header.setStretchLastSection(False)
    # Room for a two-line heading. Qt sizes a header to ONE line of text and then
    # clips, so an embedded newline in a label is invisible without this: the wrapped
    # headings would simply lose their second line, and the column would read
    # "Total Work days" with no indication that anything was missing.
    if any("\n" in name for name, _ in columns):
        header.setMinimumHeight(header.fontMetrics().height() * 2 + 14)
    # Scroll rather than squash when the window is narrower than the columns.
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    # Ctrl+C and a right-click Copy. Qt gives a table selection but no copy at all,
    # so every figure in this app previously had to be retyped.
    from wtr.gui.gridcopy import enable_copy
    enable_copy(table)
    return table
