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
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from wtr.core.billable_review import Flag, distinct_hours, summarise
from wtr.gui import palette
from wtr.report.billable_sheet import SIGNAL_NAMES

COLUMNS: tuple[tuple[str, int], ...] = (
    ("Signal", 210), ("Person", 130), ("Ticket", 80), ("Hours", 80),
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

        layout = QVBoxLayout(self)
        layout.addWidget(self.heading)
        layout.addWidget(intro)
        layout.addWidget(self.summary)
        layout.addWidget(self.note)
        layout.addWidget(self.table, 1)

    # ------------------------------------------------------------------ render

    def show_flags(self, flags: Sequence[Flag], note: str = "") -> None:
        from PySide6.QtGui import QColor
        from PySide6.QtWidgets import QTableWidgetItem

        flags = list(flags)
        self.note.setText(note)
        self.note.setVisible(bool(note))

        if not flags:
            self.heading.setText("Nothing flagged")
            self.summary.setText(
                "No internal non-billable hours tripped any of the checks."
                if not note else "")
            self.table.setRowCount(0)
            return

        self.heading.setText(
            f"{len(flags)} flag(s) over {distinct_hours(flags):,.2f} h")
        # Each entry counted once here. The per-signal counts below deliberately
        # overlap -- one entry on a closed, stale, client-owned ticket is three --
        # so their sum is not an opportunity total and must not be read as one.
        self.summary.setText("   ".join(
            f"{SIGNAL_NAMES.get(kind, kind)}: {count} ({hours:,.2f} h)"
            for kind, count, hours in summarise(flags)))

        self.table.setRowCount(len(flags))
        highlight = QColor(palette.RED_FLAG_BG)
        text_colour = QColor(palette.RED_FLAG_FG)
        for row, flag in enumerate(flags):
            values = (SIGNAL_NAMES.get(flag.kind, flag.kind), flag.user,
                      str(flag.ticket), f"{flag.hours:,.2f}", flag.detail)
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 3:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                # Only the strongest signal is tinted. Colouring every row would
                # make the tint mean nothing, and this one is the only signal that
                # points at a specific client who could have been billed.
                if flag.kind == "client_owned_ticket":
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
