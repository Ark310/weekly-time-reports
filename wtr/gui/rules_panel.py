"""The rules that produced the numbers: the tunables, the leave weighting, the calendar.

Whatever is set here is stamped into the workbook's Validation sheet, so a reader
can always see which rules produced the numbers they are looking at.

Three sections, in the order somebody asks the questions:

1. **The four tunables.** The panel only has to produce a valid `Settings`;
   `AppState.set_rule` owns the validation, including refusing a non-positive
   baseline. That refusal is not pedantry -- Expected Work Days divides by the
   baseline, so zero makes every average `N/A` and a negative value inverts the
   entire report.

2. **Weight of a leave.** What each kind of absence actually costs. This was the
   gap: the panel showed the half-day *number* with nothing to say what it applied
   to, so "how is a sick day counted?" had no answer anywhere in the app. The table
   is derived from `wtr.core.absence` rather than written out again here -- a panel
   that describes the weighting from its own hand-maintained copy is a panel that
   will eventually describe it wrongly, and a rules screen nobody can trust is
   worse than no rules screen.

3. **Public holidays.** Below the weighting, because that is the order they apply
   in: a holiday is removed from the baseline first, and only then is leave
   subtracted from what is left -- which is why a leave day landing on a holiday
   is skipped instead of counted twice. The list comes from
   `wtr.store.holidays`, a running history, because the portal's Holidays page
   only answers "what is on it now": a holiday that explains an old report's
   Regular Days can simply stop being visible.
"""
from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QDoubleSpinBox, QFormLayout, QFrame, QHeaderView, QLabel, QScrollArea,
    QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from wtr.core.absence import WEIGHT_RULES, leave_weight_table
from wtr.core.model import Settings
from wtr.gui import palette
from wtr.store import holidays as holiday_store

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from wtr.gui.state import AppState

# (attribute on Settings, label, minimum, maximum, step)
# The minimums are the panel's own guard rail: AppState refuses a non-positive
# baseline anyway, but a spin box that cannot reach an invalid value is better
# than one that silently rejects what the user typed.
FIELDS = (
    ("regular_days_baseline", "Regular days baseline", 0.01, 7.0, 0.01),
    ("standard_hours", "Standard hours per day", 0.5, 24.0, 0.5),
    ("half_day_weight", "Half-day weight", 0.0, 1.0, 0.1),
    ("red_threshold", "Red-flag threshold (hours)", 0.0, 24.0, 0.5),
)

WEIGHT_COLUMNS = ("Leave type on the portal", "Shown in the cell as",
                  "Days deducted", "Why")
THRESHOLD_COLUMNS = ("Tier", "Average Daily Recorded Hours", "Shown as", "Meaning")
HOLIDAY_COLUMNS = ("Date", "Day", "Holiday", "Applies to")
HOLIDAY_LIMIT = 12


def _heading(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("headerTitle")
    return label


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("headerSubtitle")
    label.setWordWrap(True)
    return label


def _read_only_table(columns: tuple[str, ...]) -> QTableWidget:
    """A table for showing rules, not editing them.

    Sized to its contents and left non-scrolling: these are short lists that must
    be readable at a glance, and a rules table with its own inner scrollbar hides
    exactly the row somebody came to check.
    """
    from wtr.gui import gridcopy

    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(list(columns))
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setWordWrap(True)
    table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    table.setFrameShape(QFrame.Shape.StyledPanel)
    header = table.horizontalHeader()
    for index in range(len(columns) - 1):
        header.setSectionResizeMode(index, QHeaderView.ResizeMode.ResizeToContents)
    header.setSectionResizeMode(len(columns) - 1, QHeaderView.ResizeMode.Stretch)
    gridcopy.enable_copy(table)
    return table


def _fit_height(table: QTableWidget) -> None:
    """Make the table exactly as tall as its rows, so nothing is scrolled away."""
    table.resizeRowsToContents()
    total = table.horizontalHeader().height() + 2 * table.frameWidth()
    for row in range(table.rowCount()):
        total += table.rowHeight(row)
    table.setFixedHeight(total)


class RulesPanel(QWidget):
    """The tunables, then the leave weighting, then the calendar behind them."""

    rules_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state: AppState | None = None
        self._applying = False
        self.spins: dict[str, QDoubleSpinBox] = {}
        self._today = date.today

        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(10)

        layout.addWidget(_heading("Rules"))
        layout.addWidget(_note(
            "These four numbers produce every figure in the report, and are stamped "
            "into the workbook's Validation sheet so any sheet can be traced back "
            "to the rules that made it."))

        form_host = QWidget()
        form = QFormLayout(form_host)
        form.setContentsMargins(0, 0, 0, 0)
        for name, label, minimum, maximum, step in FIELDS:
            spin = QDoubleSpinBox()
            spin.setDecimals(2)
            spin.setRange(minimum, maximum)
            spin.setSingleStep(step)
            spin.valueChanged.connect(
                lambda value, field=name: self._on_changed(field, value))
            self.spins[name] = spin
            form.addRow(label, spin)
        layout.addWidget(form_host)

        layout.addWidget(_heading("Flag thresholds"))
        self.thresholds = _read_only_table(THRESHOLD_COLUMNS)
        layout.addWidget(self.thresholds)
        layout.addWidget(_note(
            "The two tiers are read off the Average Daily Recorded Hours column. "
            "They are deliberately not one rule: a shortfall of a few minutes and a "
            "shortfall of an hour are different conversations, and colouring them "
            "the same makes the red mean less."))

        layout.addWidget(_heading("Weight of a leave"))
        layout.addWidget(_note(
            "What each kind of absence costs. Expected Work Days is the baseline "
            "minus these, floored at zero, and Expected Hours follows from it -- so "
            "approved time off lowers the expectation instead of making somebody "
            "look short for being legitimately away."))
        self.weights = _read_only_table(WEIGHT_COLUMNS)
        layout.addWidget(self.weights)

        self.weight_rules = _note("")
        layout.addWidget(self.weight_rules)

        layout.addWidget(_heading("Public holidays"))
        self.holiday_note = _note("")
        layout.addWidget(self.holiday_note)
        self.holidays = _read_only_table(HOLIDAY_COLUMNS)
        layout.addWidget(self.holidays)
        layout.addStretch(1)

        # Scrolled as a whole rather than per-table: the sections read top to
        # bottom in the order the rules apply, and three independently scrolling
        # boxes would break that reading.
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(scroll)

        self._fill_weight_rules()
        self._fill_thresholds(Settings())
        self.refresh_holidays()

    # ------------------------------------------------------------------ state

    def set_state(self, state: AppState) -> None:
        self._state = state
        self.refresh()

    def refresh(self) -> None:
        if self._state is None:
            return
        self._applying = True
        try:
            for name, spin in self.spins.items():
                spin.setValue(float(getattr(self._state.settings, name)))
        finally:
            self._applying = False
        self._fill_weights(self._state.settings)
        self._fill_thresholds(self._state.settings)
        self.refresh_holidays()

    # ---------------------------------------------------------------- filling

    def _fill_weights(self, settings) -> None:
        rows = leave_weight_table(settings)
        self.weights.setRowCount(len(rows))
        for row, (portal_type, marker, weight, note) in enumerate(rows):
            for column, text in enumerate(
                    (portal_type, marker, f"{weight:.2f}", note)):
                item = QTableWidgetItem(text)
                if column == 2:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight
                                          | Qt.AlignmentFlag.AlignVCenter)
                self.weights.setItem(row, column, item)
        _fit_height(self.weights)

    def _fill_thresholds(self, settings) -> None:
        """Red, amber and clean, with the actual numbers rather than a description.

        Spelled out because the boundary is the whole point and it is easy to state
        loosely: "below 7" covers both tiers, and "6.90 or above is amber" would
        make 8.00 amber too. The band is half-open -- 6.90 IS amber, 7.00 is not.
        """
        red_below = settings.red_threshold
        clean_from = settings.standard_hours
        rows = [
            ("Red flag", f"below {red_below:.2f}", "red fill, dark red text",
             f"Below the Red-flag threshold set above. A real shortfall."),
            ("Amber", f"{red_below:.2f} up to but not including {clean_from:.2f}",
             "amber fill, brown text",
             "Cleared the red-flag threshold but short of a standard working day."),
            ("Clean", f"{clean_from:.2f} and above", "no fill",
             "Met the standard working day set above."),
        ]
        self.thresholds.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                if column == 0:
                    tint = (palette.RED_FLAG_BG if row == 0
                            else palette.AMBER_FLAG_BG if row == 1 else None)
                    ink = (palette.RED_FLAG_FG if row == 0
                           else palette.AMBER_FLAG_FG if row == 1 else None)
                    if tint:
                        # Tinted in the same pair the grid uses, so the row is
                        # recognisable as the colour it describes.
                        item.setBackground(QBrush(QColor(tint)))
                        item.setForeground(QBrush(QColor(ink)))
                self.thresholds.setItem(row, column, item)
        _fit_height(self.thresholds)

    def threshold_row_count(self) -> int:
        return self.thresholds.rowCount()

    def threshold_cell(self, row: int, column: int) -> str:
        item = self.thresholds.item(row, column)
        return "" if item is None else item.text()

    def _fill_weight_rules(self) -> None:
        self.weight_rules.setText(
            "\n".join(f"•  {rule}" for rule in WEIGHT_RULES))

    def refresh_holidays(self, entries=None) -> None:
        """Show the stored holiday history, or `entries` when given.

        `entries` exists so a caller that has just scraped the calendar can show it
        without a round trip through the file -- and so a test never has to write to
        a real home directory to exercise this.
        """
        stored = list(entries) if entries is not None else holiday_store.load()
        locations = self._configured_locations()
        shown = holiday_store.nearest(stored, self._today(), HOLIDAY_LIMIT)

        self.holidays.setRowCount(len(shown))
        for row, entry in enumerate(shown):
            applies = entry.location or "(unspecified)"
            if locations and entry.location and entry.location not in locations:
                # Named, not hidden. Simcoe Day is Onshore-only and was NOT counted
                # for the Onshore team's Regular Days -- a holiday quietly missing
                # from this list is how that goes unnoticed a second time.
                applies = f"{entry.location} - not in your holiday locations"
            values = (entry.day.isoformat(), entry.day.strftime("%a"),
                      entry.name, applies)
            for column, text in enumerate(values):
                self.holidays.setItem(row, column, QTableWidgetItem(text))
        _fit_height(self.holidays)

        if not stored:
            self.holiday_note.setText(
                "Nothing recorded yet. Every run files the holidays the portal "
                "showed it, so this fills in from the next report onwards. The "
                "portal's Holidays page only answers “what is on it now”, "
                "which is why a history is kept here rather than read fresh.")
            return
        scope = (", ".join(sorted(locations)) if locations
                 else "no locations configured")
        self.holiday_note.setText(
            f"{len(shown)} of {len(stored)} recorded holiday(s), the ones "
            f"closest to today. "
            f"A holiday in your locations ({scope}) is taken off the baseline "
            f"BEFORE leave is subtracted, so a leave day falling on one is not "
            f"deducted twice.")

    def _configured_locations(self) -> set[str]:
        if self._state is None:
            return set()
        return {str(loc) for loc in self._state.settings.holiday_locations}

    # ------------------------------------------------------------------ probes

    def weight_row_count(self) -> int:
        return self.weights.rowCount()

    def weight_cell(self, row: int, column: int) -> str:
        item = self.weights.item(row, column)
        return "" if item is None else item.text()

    def holiday_row_count(self) -> int:
        return self.holidays.rowCount()

    def holiday_cell(self, row: int, column: int) -> str:
        item = self.holidays.item(row, column)
        return "" if item is None else item.text()

    def holiday_note_text(self) -> str:
        return self.holiday_note.text()

    def weight_rules_text(self) -> str:
        return self.weight_rules.text()

    # ------------------------------------------------------------------ events

    def _on_changed(self, field: str, value: float) -> None:
        if self._applying or self._state is None:
            return
        self._state.set_rule(field, value)
        # Read back rather than trusting the spin box: set_rule may have refused
        # the value, and the panel must show what the report will actually use.
        self.refresh()
        self.rules_changed.emit()
