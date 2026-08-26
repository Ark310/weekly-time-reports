"""Departmental summary — one row per department, no member detail.

For reading the week at rollup level. The per-head average here is the same figure
the workbook writes into column N (`=M/T`, the sum of members' averages over the
count of members with a numeric average), so the tab and the sheet cannot tell the
reader two different things.

`Team Count` deliberately counts only members with a numeric average, which is what
reproduces the legacy divisors — SQA's 14 is 15 members minus `slena`, whose
average is N/A because he was absent all week.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QLabel, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from wtr.core.calendar import week_label
from wtr.gui import palette
from wtr.gui.gridcopy import enable_copy

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from wtr.core.model import WeeklyReport

NA = "N/A"

COLUMNS: tuple[tuple[str, int], ...] = (
    ("Department", 190), ("Team Count", 100), ("Grand Total", 110),
    ("Per-head Average", 140), ("Billable", 100), ("Non-Billable", 110),
    ("Billable %", 100),
)


class DepartmentsPane(QWidget):
    """One row per department, plus a company total row."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.heading = QLabel("No report yet.")
        self.heading.setObjectName("previewHeading")

        self.table = QTableWidget(0, len(COLUMNS))
        enable_copy(self.table)
        self.table.setHorizontalHeaderLabels([name for name, _ in COLUMNS])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for index, (_, width) in enumerate(COLUMNS):
            self.table.setColumnWidth(index, width)
        header.setStretchLastSection(True)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addWidget(self.table, 1)

    def show_report(self, report: WeeklyReport) -> None:
        threshold = (report.settings_used.red_threshold
                     if report.settings_used is not None else 7.0)
        self.heading.setText(
            f"{week_label(report.window)} — {len(report.departments)} department(s)")

        rows = list(report.departments)
        self.table.setRowCount(len(rows) + 1)          # + the company total

        for row, dept in enumerate(rows):
            per_head = dept.per_head_average
            billable = dept.billable_hours
            nonbillable = dept.nonbillable_hours
            total = billable + nonbillable
            share = (100.0 * billable / total) if total else 0.0
            flagged = per_head is not None and per_head < threshold
            values = (
                dept.name or "(no department)",
                str(dept.team_count),
                f"{dept.grand_total:,.2f}",
                NA if per_head is None else f"{per_head:.4f}",
                f"{billable:,.2f}", f"{nonbillable:,.2f}", f"{share:.1f}%",
            )
            self._set_row(row, values, flagged=flagged, bold=False)

        total_billable = report.billable_total
        total_nonbillable = report.nonbillable_total
        grand = report.grand_total
        share = (100.0 * total_billable / grand) if grand else 0.0
        self._set_row(
            len(rows),
            ("All departments", str(sum(d.team_count for d in rows)),
             f"{grand:,.2f}", "", f"{total_billable:,.2f}",
             f"{total_nonbillable:,.2f}", f"{share:.1f}%"),
            flagged=False, bold=True)

    def _set_row(self, row: int, values, *, flagged: bool, bold: bool) -> None:
        for column, text in enumerate(values):
            item = QTableWidgetItem(text)
            if column >= 1:
                item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                      | Qt.AlignmentFlag.AlignVCenter)
            if bold:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            if flagged:
                item.setBackground(QBrush(QColor(palette.RED_FLAG_BG)))
                item.setForeground(QBrush(QColor(palette.RED_FLAG_FG)))
            self.table.setItem(row, column, item)

    # ------------------------------------------------------------------ probes

    def row_count(self) -> int:
        return self.table.rowCount()

    def cell_text(self, row: int, column_name: str) -> str:
        names = [name for name, _ in COLUMNS]
        item = self.table.item(row, names.index(column_name))
        return "" if item is None else item.text()
