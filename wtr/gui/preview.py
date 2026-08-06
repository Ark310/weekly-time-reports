"""The finished grid and every deviation, shown before anything is written.

This pane is the last line of defence. The live portal runs produced 94–102
deviations, including five people whose hours were silently excluded from every
department total. If this panel truncates or buries them, a wrong report ships
with nobody having seen the warning — so **no cap, ever**. The CLI prints only
the first twenty and says so; a window has room for all of them.

Flagged averages use the same pale-pink-fill / dark-red-text pair the workbook
applies, derived from `wtr/report/brand.py`, so a cell flagged here looks like the
cell the reader will open in Excel.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QLabel, QSplitter, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)
from PySide6.QtCore import Qt

from wtr.core.calendar import week_label
from wtr.gui import palette

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from wtr.core.model import WeeklyReport

NA = "N/A"

MEMBER_COLUMNS = ("Member", "Department", "Grand Total", "Regular Days",
                  "Absent days", "Days Reported", "Average")
DEVIATION_COLUMNS = ("Kind", "Subject", "Detail")


class PreviewPane(QWidget):
    """Member grid plus the full deviation list."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._report: WeeklyReport | None = None

        self.heading = QLabel("No report yet — run a pull to see the preview.")
        self.members = _table(MEMBER_COLUMNS)
        self.deviations = _table(DEVIATION_COLUMNS)
        self.deviation_heading = QLabel("Deviations")

        split = QSplitter(Qt.Orientation.Vertical)
        upper, lower = QWidget(), QWidget()
        upper_layout, lower_layout = QVBoxLayout(upper), QVBoxLayout(lower)
        for lay in (upper_layout, lower_layout):
            lay.setContentsMargins(0, 0, 0, 0)
        upper_layout.addWidget(self.members)
        lower_layout.addWidget(self.deviation_heading)
        lower_layout.addWidget(self.deviations)
        split.addWidget(upper)
        split.addWidget(lower)

        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addWidget(split)

    # ------------------------------------------------------------------ render

    def show_report(self, report: WeeklyReport) -> None:
        self._report = report
        threshold = (report.settings_used.red_threshold
                     if report.settings_used is not None else 7.0)
        self.heading.setText(
            f"{week_label(report.window)} — {len(report.members)} member(s), "
            f"{len(report.departments)} department(s)")

        rows = report.members
        self.members.setRowCount(len(rows))
        for row, member in enumerate(rows):
            average = member.average
            cells = [
                member.username,
                member.department,
                f"{member.grand_total:.2f}",
                f"{member.regular_days:.2f}",
                f"{member.absent_days:.2f}",
                f"{member.days_reported:.2f}",
                # A fully absent member is N/A, never 0.00. Showing a zero would
                # read as "logged nothing" and invite a wrong conversation about
                # a real person who was on approved leave.
                NA if average is None else f"{average:.4f}",
            ]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if average is not None and average < threshold:
                    item.setBackground(QBrush(QColor(palette.RED_FLAG_BG)))
                    item.setForeground(QBrush(QColor(palette.RED_FLAG_FG)))
                self.members.setItem(row, column, item)

        deviations = report.deviations
        self.deviation_heading.setText(f"Deviations ({len(deviations)})")
        # No cap. The live runs produced 94-102, including five people whose
        # hours were silently excluded -- truncating here would let a wrong
        # report ship unnoticed.
        self.deviations.setRowCount(len(deviations))
        for row, deviation in enumerate(deviations):
            for column, text in enumerate(
                    (deviation.kind, deviation.subject, deviation.detail)):
                self.deviations.setItem(row, column, QTableWidgetItem(text))

    # ------------------------------------------------------------------ probes

    def deviation_count(self) -> int:
        return self.deviations.rowCount()

    def member_count(self) -> int:
        return self.members.rowCount()

    def cell_text(self, row: int, column_name: str) -> str:
        item = self.members.item(row, MEMBER_COLUMNS.index(column_name))
        return "" if item is None else item.text()

    def is_flagged(self, row: int) -> bool:
        """Whether the row carries the workbook's flagged-cell colours."""
        item = self.members.item(row, MEMBER_COLUMNS.index("Average"))
        if item is None:
            return False
        return item.background().color().name().lower() == palette.RED_FLAG_BG


def _table(columns: tuple[str, ...]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(list(columns))
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    return table
