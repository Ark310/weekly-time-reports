"""The four tunable rules: baseline, standard hours, half-day weight, threshold.

Whatever is set here is stamped into the workbook's Validation sheet, so a reader
can always see which rules produced the numbers they are looking at.

The panel only has to produce a valid `Settings`; `AppState.set_rule` owns the
validation, including refusing a non-positive baseline. That refusal is not
pedantry — Days Reported divides by the baseline, so zero makes every average
`N/A` and a negative value inverts the entire report.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDoubleSpinBox, QFormLayout, QWidget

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


class RulesPanel(QWidget):
    """Spin boxes over `AppState.settings`."""

    rules_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state: AppState | None = None
        self._applying = False
        self.spins: dict[str, QDoubleSpinBox] = {}

        layout = QFormLayout(self)
        for name, label, minimum, maximum, step in FIELDS:
            spin = QDoubleSpinBox()
            spin.setDecimals(2)
            spin.setRange(minimum, maximum)
            spin.setSingleStep(step)
            spin.valueChanged.connect(
                lambda value, field=name: self._on_changed(field, value))
            self.spins[name] = spin
            layout.addRow(label, spin)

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

    # ------------------------------------------------------------------ events

    def _on_changed(self, field: str, value: float) -> None:
        if self._applying or self._state is None:
            return
        self._state.set_rule(field, value)
        # Read back rather than trusting the spin box: set_rule may have refused
        # the value, and the panel must show what the report will actually use.
        self.refresh()
        self.rules_changed.emit()
