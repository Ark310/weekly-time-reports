"""The Billable review tab: internal hours that may be unbilled client work.

Measured on a real week: "Contoso" is the largest client in the ledger at 25,195
hours YTD and **20% billable**, where real clients run 37-79%. In one week, 562 of
636 Contoso hours were non-billable, 252 of them against tickets marked Closed.

The framing matters and is deliberate. Every row is a prompt to check, never an
accusation: internal work is real, and a closed ticket can legitimately take a late
correction. So the pane leads with the hours and the ticket -- enough to settle any
single row in seconds -- and says so in the header.
"""
from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QVBoxLayout,
    QWidget,
)

from wtr.core.billable_review import (
    Flag, distinct_hours, merge_flags, summarise,
)
from wtr.gui import palette
from wtr.report.billable_sheet import SIGNAL_NAMES

COLUMNS: tuple[tuple[str, int], ...] = (
    # Signal is wide because a merged row names every reason it tripped, and
    # "Internal work outweighed client work + Most of the week on one ticket" is a
    # realistic value rather than a contrived one.
    ("Signal", 330), ("Person", 130), ("Ticket", 80), ("Hours", 80),
    ("Detail", 620),
)

INTRO = ("Internal (Contoso) hours recorded as non-billable that may be billable "
         "client work. Each row is a prompt to check, not a conclusion.")


class BillableReviewPane(QWidget):
    """Summary line, then one row per flag, worst first."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from wtr.gui.preview import _table          # same slack/elide behaviour

        self.heading = QLabel("No run yet.")
        self.heading.setObjectName("headerTitle")
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.note = QLabel("")
        self.note.setWordWrap(True)
        self.note.setObjectName("headerSubtitle")
        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        intro.setObjectName("headerSubtitle")

        self.table = _table(COLUMNS)

        # Export just this table, so the review can be pulled apart in Excel
        # without carrying the whole 3 MB workbook around.
        self.export_button = QPushButton("Export this table to Excel")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_dialog)
        self.export_status = QLabel("")
        self.export_status.setObjectName("headerSubtitle")

        export_row = QHBoxLayout()
        export_row.addWidget(self.export_button)
        export_row.addWidget(self.export_status, 1)

        self._rows: list = []
        self._week = ""

        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addWidget(intro)
        layout.addWidget(self.summary)
        layout.addWidget(self.note)
        layout.addLayout(export_row)
        layout.addWidget(self.table, 1)

    # ------------------------------------------------------------------ render

    def show_flags(self, flags: Sequence[Flag], note: str = "",
                   week: str = "") -> None:
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QTableWidgetItem

        flags = list(flags)
        self._week = week
        self.note.setText(note)
        self.note.setVisible(bool(note))

        if not flags:
            self._rows = []
            self.export_button.setEnabled(False)
            self.heading.setText("Nothing flagged")
            self.summary.setText(
                "No internal non-billable hours tripped any of the checks."
                if not note else "")
            self.table.setRowCount(0)
            return

        rows = merge_flags(flags)
        # Rows first, because that is what is on screen. The flag count is kept
        # beside it since the per-signal summary below counts flags, not rows, and
        # two numbers that disagree with no explanation read as a bug.
        self.heading.setText(
            f"{len(rows)} row(s) from {len(flags)} flag(s), "
            f"{distinct_hours(flags):,.2f} h")
        # Each entry counted once here. The per-signal counts below deliberately
        # overlap -- one entry on a closed, stale, client-owned ticket is three --
        # so their sum is not an opportunity total and must not be read as one.
        self.summary.setText("   ".join(
            f"{SIGNAL_NAMES.get(kind, kind)}: {count} ({hours:,.2f} h)"
            for kind, count, hours in summarise(flags)))

        # One row per time entry, every reason it tripped. The merge key is the
        # ledger entry id, because two different entries can share a person, a
        # ticket and a duration -- see merge_flags.
        self._rows = rows
        self.export_button.setEnabled(True)
        self.table.setRowCount(len(rows))
        highlight = QColor(palette.RED_FLAG_BG)
        text_colour = QColor(palette.RED_FLAG_FG)
        for row, flag in enumerate(rows):
            values = (" + ".join(SIGNAL_NAMES.get(k, k) for k in flag.kinds),
                      flag.user, str(flag.ticket), f"{flag.hours:,.2f}",
                      "  |  ".join(flag.details))
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                # Only the strongest signal is tinted. Colouring every row would
                # make the tint mean nothing, and this one is the only signal that
                # points at a specific client who could have been billed.
                if "client_owned_ticket" in flag.kinds:
                    item.setBackground(highlight)
                    item.setForeground(text_colour)
                self.table.setItem(row, column, item)

    # ------------------------------------------------------------------ testing

    def row_count(self) -> int:
        return self.table.rowCount()

    def heading_text(self) -> str:
        return self.heading.text()

    def summary_text(self) -> str:
        return self.summary.text()

    def note_text(self) -> str:
        return self.note.text()

    # ------------------------------------------------------------------ export

    def export_dialog(self, path: str | None = None) -> str | None:
        """Ask for a filename and write the table. `path` bypasses the dialog.

        Failures are reported rather than raised: this is a convenience beside the
        real workbook, and a traceback over a locked file would be out of all
        proportion to it.
        """
        if path is None:
            suggested = f"Billable Review {self._week or 'export'}.xlsx".replace(
                "/", "-")
            path, _ = QFileDialog.getSaveFileName(
                self, "Export the billable review", suggested,
                "Excel workbook (*.xlsx)")
            if not path:
                return None
        try:
            written = export_rows(self._rows, path, week=self._week)
        except OSError as exc:
            self.export_status.setText(f"Could not write it: {exc}")
            QMessageBox.warning(self, "Export failed", str(exc))
            return None
        self.export_status.setText(f"Exported {len(self._rows)} row(s) to {written}")
        return str(written)


def export_rows(rows, path, *, week: str = ""):
    """Write merged review rows to their own workbook. Returns the path.

    A header line carries the week and the time it was written, because this file
    leaves the app: sitting on somebody's desktop a week later, a bare grid says
    nothing about which week it covers or how old it is.
    """
    from datetime import datetime
    from pathlib import Path

    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter

    from wtr.report import brand

    workbook = Workbook()
    ws = workbook.active
    ws.title = "Billable Review"

    ws.cell(row=1, column=1, value="BILLABLE REVIEW").font = brand.BOLD
    ws.cell(row=2, column=1,
            value=(f"Week {week}. " if week else "")
            + f"Exported {datetime.now().strftime('%Y-%m-%d %H:%M')}. "
            + "Internal (Contoso) hours recorded as non-billable that may be "
            + "billable client work; each row is a prompt to check, not a "
            + "conclusion.")

    header_row = 4
    for index, (heading, width) in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=header_row, column=index, value=heading)
        cell.font = brand.HEADER_FONT
        cell.fill = brand.HEADER_FILL
        # The pane's pixel widths are far too wide as Excel character units.
        ws.column_dimensions[get_column_letter(index)].width = min(width / 7, 100)

    row = header_row + 1
    for flag in rows:
        ws.cell(row=row, column=1,
                value=" + ".join(SIGNAL_NAMES.get(k, k) for k in flag.kinds))
        ws.cell(row=row, column=2, value=flag.user)
        ws.cell(row=row, column=3, value=str(flag.ticket))
        hours = ws.cell(row=row, column=4, value=round(flag.hours, 2))
        hours.number_format = brand.HOURS_FORMAT
        ws.cell(row=row, column=5, value="  |  ".join(flag.details))
        row += 1

    if row > header_row + 1:
        ws.auto_filter.ref = (f"A{header_row}:"
                              f"{get_column_letter(len(COLUMNS))}{row - 1}")
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(target)
    return target
