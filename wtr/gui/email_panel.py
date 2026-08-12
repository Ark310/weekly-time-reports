"""Email and schedule settings: sender, recipients, weekly slot, send now.

No password is collected here and none is stored. Outlook sends through the
profile the user is already signed into, so the only thing this panel needs is
*who to send to*.

The schedule state is read back from Windows with `task_status()` rather than
remembered locally. A panel that displays what it last registered would keep
claiming a schedule exists after someone deleted the task in Task Scheduler, and
nobody would find out until a week of reports went missing.

Both outbound actions take an injected seam (`dispatcher`, `runner`), so a test can
drive this panel without sending mail or touching a real scheduled task.
"""
from __future__ import annotations

from datetime import datetime

from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QTimeEdit, QVBoxLayout, QWidget,
)

from wtr.notify.schedule import DAYS

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from wtr.gui.state import AppState

RECIPIENT_HINT = ("One address per line. These are ordinary settings, not "
                  "secrets — no password is stored for email.")
LOGGED_ON_NOTE = ("The weekly task runs only while you are signed in to Windows. "
                  "Outlook cannot be driven from a logged-out session.")


class EmailPanel(QWidget):
    """Sender, recipients, the weekly slot, and the two outbound actions."""

    settings_changed = Signal()
    send_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state: AppState | None = None
        self._config: dict = {}
        self._applying = False

        self.sender = QLineEdit()
        self.sender.setPlaceholderText("leave blank to send as your default account")
        self.sender.editingFinished.connect(self._on_changed)

        self.recipients = QPlainTextEdit()
        self.recipients.setPlaceholderText("user@contoso.example")
        self.recipients.setFixedHeight(96)
        self.recipients.textChanged.connect(self._on_changed)

        self.subject = QLineEdit()
        self.subject.setPlaceholderText("leave blank for the default subject")
        self.subject.editingFinished.connect(self._on_changed)

        hint = QLabel(RECIPIENT_HINT)
        hint.setWordWrap(True)
        hint.setObjectName("headerSubtitle")

        mail_form = QFormLayout()
        mail_form.addRow("Send as", self.sender)
        mail_form.addRow("Recipients", self.recipients)
        # Directly under the field it describes. Below "Subject" it read as advice
        # about subject lines, which is not what it says.
        mail_form.addRow("", hint)
        mail_form.addRow("Subject", self.subject)

        mail_box = QGroupBox("Email")
        mail_box.setLayout(mail_form)

        self.day = QComboBox()
        self.day.addItems(list(DAYS))
        self.day.currentTextChanged.connect(self._on_changed)
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.time.timeChanged.connect(self._on_changed)

        self.schedule_status = QLabel("Not scheduled")
        self.enable_button = QPushButton("Enable weekly email")
        self.disable_button = QPushButton("Disable")
        self.check_button = QPushButton("Check")
        self.enable_button.clicked.connect(self.enable_schedule)
        self.disable_button.clicked.connect(self.disable_schedule)
        self.check_button.clicked.connect(self.refresh_schedule_status)

        buttons = QHBoxLayout()
        buttons.addWidget(self.enable_button)
        buttons.addWidget(self.disable_button)
        buttons.addWidget(self.check_button)
        buttons.addStretch(1)

        schedule_form = QFormLayout()
        schedule_form.addRow("Day", self.day)
        schedule_form.addRow("Time", self.time)
        schedule_form.addRow("Status", self.schedule_status)
        schedule_form.addRow("", _wrapped(LOGGED_ON_NOTE))
        schedule_form.addRow("", _row(buttons))

        schedule_box = QGroupBox("Weekly automation")
        schedule_box.setLayout(schedule_form)

        self.send_button = QPushButton("Email the current report now")
        self.send_button.setEnabled(False)          # nothing to send until a run
        self.send_button.clicked.connect(self.send_requested.emit)

        # Left-aligned rather than added straight to the column layout: stretched
        # across a 1400px window the button read as a banner, not something to press.
        send_row = QHBoxLayout()
        send_row.addWidget(self.send_button)
        send_row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.addWidget(mail_box)
        layout.addWidget(schedule_box)
        layout.addLayout(send_row)
        layout.addStretch(1)

    # ------------------------------------------------------------------ state

    def set_config(self, config: dict) -> None:
        self._config = config
        self._applying = True
        try:
            self.sender.setText(config.get("email_sender") or "")
            self.recipients.setPlainText(
                "\n".join(config.get("email_recipients") or []))
            self.subject.setText(config.get("email_subject") or "")
            day = (config.get("email_schedule_day") or "MON").upper()
            self.day.setCurrentText(day if day in DAYS else "MON")
            from PySide6.QtCore import QTime
            hours, _, minutes = (config.get("email_schedule_time")
                                 or "09:00").partition(":")
            self.time.setTime(QTime(int(hours or 9), int(minutes or 0)))
        finally:
            self._applying = False
        # Deliberately NOT querying the scheduler here. task_status() shells out to
        # schtasks, so doing it on every construction cost a subprocess during app
        # startup and, worse, meant every GUI test touched the real Windows
        # scheduler. The status is fetched when the user asks, or after an
        # enable/disable where the answer is what they just changed.
        self.schedule_status.setText("Unknown — press Check")

    def recipient_list(self) -> list[str]:
        """One address per line, blanks dropped."""
        return [line.strip() for line in self.recipients.toPlainText().splitlines()
                if line.strip()]

    def set_report_available(self, available: bool) -> None:
        self.send_button.setEnabled(available)

    # ------------------------------------------------------------------ events

    def _on_changed(self) -> None:
        if self._applying:
            return
        self._config["email_sender"] = self.sender.text().strip() or None
        self._config["email_recipients"] = self.recipient_list()
        self._config["email_subject"] = self.subject.text().strip() or None
        self._config["email_schedule_day"] = self.day.currentText()
        self._config["email_schedule_time"] = self.time.time().toString("HH:mm")
        self.settings_changed.emit()

    # --------------------------------------------------------------- schedule

    def enable_schedule(self, *, runner=None) -> str | None:
        """Register the weekly task. Reports the real outcome, never an assumed one."""
        from wtr.notify.schedule import ScheduleError, register_weekly

        if not self.recipient_list():
            self.schedule_status.setText(
                "Add at least one recipient before scheduling")
            return None
        try:
            register_weekly(day=self.day.currentText(),
                            time=self.time.time().toString("HH:mm"),
                            runner=runner)
        except (ScheduleError, ValueError) as exc:
            self.schedule_status.setText(f"Could not schedule: {exc}")
            return None
        self.refresh_schedule_status(runner=runner)
        return self.schedule_status.text()

    def disable_schedule(self, *, runner=None) -> None:
        from wtr.notify.schedule import ScheduleError, unregister

        try:
            unregister(runner=runner)
        except ScheduleError as exc:
            self.schedule_status.setText(f"Could not remove: {exc}")
            return
        self.refresh_schedule_status(runner=runner)

    def refresh_schedule_status(self, *, runner=None, now=None) -> str:
        """Read the task's real state from Windows. Returns the text it displayed.

        `now` is a seam so the checked-at stamp is testable.

        Deliberately not cached: a panel showing what it last registered would keep
        claiming a schedule exists after the task was deleted elsewhere.
        """
        from wtr.notify.schedule import task_status

        stamp = (now or datetime.now)().strftime("%H:%M:%S")
        try:
            status = task_status(runner=runner)
        except Exception as exc:                   # noqa: BLE001 - reported, not raised
            # Never "Not scheduled" here. That is what Windows says when no task
            # exists, and showing it when we could not even ask hides a broken
            # check behind a plausible answer -- measured: an OSError from a
            # missing schtasks produced exactly the same text as a real "no task".
            self.schedule_status.setText(
                f"Could not check at {stamp} — {type(exc).__name__}: {exc}")
            return self.schedule_status.text()

        # Every branch carries the time it was checked. Without it the label
        # changes once and then never again, so pressing Check a second time looks
        # like a dead button -- which is exactly how it was reported.
        if status is None:
            self.schedule_status.setText(f"Not scheduled — checked {stamp}")
        else:
            self.schedule_status.setText(
                f"Scheduled — {self.day.currentText()} "
                f"{self.time.time().toString('HH:mm')} ({status}) — checked {stamp}")
        return self.schedule_status.text()


def _wrapped(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName("headerSubtitle")
    return label


def _row(layout) -> QWidget:
    holder = QWidget()
    holder.setLayout(layout)
    return holder
