"""Email and schedule settings: sender, recipients, the weekly slot, validation.

No password is collected here and none is stored. Outlook sends through the
profile the user is already signed into, so the only thing this panel needs is
*who to send to*.

**Two recipient lists, deliberately.** The weekly task and the test button do not
share one: with a single list, every test send goes to the whole distribution list,
and testing safely means editing the saved list and remembering to put it back --
which an interrupted run leaves pointing at whoever was testing. So "Test send" has
its own recipients and the weekly automation has its own.

The schedule state is read back from Windows with `task_status()` rather than
remembered locally. A panel that displays what it last registered would keep
claiming a schedule exists after someone deleted the task in Task Scheduler, and
nobody would find out until a week of reports went missing.

Every outbound action takes an injected seam (`dispatcher`, `runner`, `probe`), so a
test can drive this panel without sending mail, touching a real scheduled task, or
starting Outlook.
"""
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QScrollArea, QTimeEdit, QVBoxLayout,
    QWidget,
)

from wtr.notify.schedule import DAYS

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from wtr.gui.state import AppState

RECIPIENT_HINT = ("These are ordinary settings, not secrets — no password is stored "
                  "for email. Outlook sends through the account you are already "
                  "signed into.")
TEST_HINT = ("One address per line. Used only by the button below, and kept separate "
             "from the weekly list so a test never mails the whole team.")
SCHEDULE_HINT = ("One address per line. Who the weekly task emails — saved with the "
                 "schedule, so a test send cannot change it by accident.")
LOGGED_ON_NOTE = ("The weekly task runs only while you are signed in to Windows. "
                  "Outlook cannot be driven from a logged-out session.")


class EmailPanel(QWidget):
    """Sender, both recipient lists, the weekly slot, and the outbound actions."""

    settings_changed = Signal()
    send_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state: AppState | None = None
        self._config: dict = {}
        self._applying = False

        # --- shared settings
        self.sender = QLineEdit()
        self.sender.setPlaceholderText("leave blank to send as your default account")
        self.sender.editingFinished.connect(self._on_changed)

        self.subject = QLineEdit()
        self.subject.setPlaceholderText("leave blank for the default subject")
        self.subject.editingFinished.connect(self._on_changed)

        settings_form = QFormLayout()
        settings_form.addRow("Send as", self.sender)
        settings_form.addRow("Subject", self.subject)
        settings_form.addRow("", _hint(RECIPIENT_HINT))
        settings_box = QGroupBox("Email settings")
        settings_box.setLayout(settings_form)

        # --- test send
        self.recipients = QPlainTextEdit()
        self.recipients.setPlaceholderText("user@contoso.example")
        # Fixed is safe now the panel scrolls: a minimum let the box expand to
        # fill the scroll area and a single address sat in a 280px void.
        self.recipients.setFixedHeight(78)
        self.recipients.textChanged.connect(self._on_changed)

        self.send_button = QPushButton("Send a test email now")
        self.send_button.setEnabled(False)          # nothing to send until a run
        self.send_button.clicked.connect(self.send_requested.emit)

        test_form = QFormLayout()
        test_form.addRow("Test recipients", self.recipients)
        test_form.addRow("", _hint(TEST_HINT))
        test_form.addRow("", _row(_left(self.send_button)))
        test_box = QGroupBox("Test send")
        test_box.setLayout(test_form)

        # --- weekly automation
        self.schedule_recipients = QPlainTextEdit()
        self.schedule_recipients.setPlaceholderText("user@contoso.example")
        self.schedule_recipients.setFixedHeight(78)
        self.schedule_recipients.textChanged.connect(self._on_changed)

        self.day = QComboBox()
        self.day.addItems(list(DAYS))
        self.day.currentTextChanged.connect(self._on_changed)
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.time.timeChanged.connect(self._on_changed)

        self.schedule_status = QLabel("Unknown — press Check")
        self.validation_status = QLabel("")
        self.validation_status.setWordWrap(True)
        self.validation_status.setObjectName("headerSubtitle")

        self.enable_button = QPushButton("Enable weekly email")
        self.disable_button = QPushButton("Disable")
        self.check_button = QPushButton("Check")
        self.validate_button = QPushButton("Validate setup")
        self.enable_button.clicked.connect(self.enable_schedule)
        self.disable_button.clicked.connect(self.disable_schedule)
        self.check_button.clicked.connect(self.refresh_schedule_status)
        self.validate_button.clicked.connect(self.validate_setup)

        buttons = QHBoxLayout()
        for button in (self.enable_button, self.disable_button,
                       self.check_button, self.validate_button):
            buttons.addWidget(button)
        buttons.addStretch(1)

        schedule_form = QFormLayout()
        schedule_form.addRow("Recipients", self.schedule_recipients)
        schedule_form.addRow("", _hint(SCHEDULE_HINT))
        schedule_form.addRow("Day", self.day)
        schedule_form.addRow("Time", self.time)
        schedule_form.addRow("Status", self.schedule_status)
        schedule_form.addRow("", _hint(LOGGED_ON_NOTE))
        schedule_form.addRow("", _row(buttons))
        schedule_form.addRow("Checks", self.validation_status)

        schedule_box = QGroupBox("Weekly automation")
        schedule_box.setLayout(schedule_form)

        # Scrolled, because the three sections are taller than a short window:
        # unscrolled, Qt compressed the last group box and the validation results
        # fell off the bottom of the page where nobody could read them.
        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(0, 0, 0, 0)
        inner_layout.addWidget(settings_box)
        inner_layout.addWidget(test_box)
        inner_layout.addWidget(schedule_box)
        inner_layout.addStretch(1)

        self.scroll = QScrollArea()
        self.scroll.setWidget(inner)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.scroll)

    # ------------------------------------------------------------------ state

    def set_config(self, config: dict) -> None:
        self._config = config
        self._applying = True
        try:
            self.sender.setText(config.get("email_sender") or "")
            self.recipients.setPlainText(
                "\n".join(config.get("email_recipients") or []))
            self.schedule_recipients.setPlainText(
                "\n".join(config.get("email_schedule_recipients") or []))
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
        """The TEST recipients. One address per line, blanks dropped."""
        return _addresses(self.recipients.toPlainText())

    def schedule_recipient_list(self) -> list[str]:
        """Who the weekly task emails."""
        return _addresses(self.schedule_recipients.toPlainText())

    def set_report_available(self, available: bool) -> None:
        self.send_button.setEnabled(available)

    # ------------------------------------------------------------------ events

    def _on_changed(self) -> None:
        if self._applying:
            return
        self._config["email_sender"] = self.sender.text().strip() or None
        self._config["email_recipients"] = self.recipient_list()
        self._config["email_schedule_recipients"] = self.schedule_recipient_list()
        self._config["email_subject"] = self.subject.text().strip() or None
        self._config["email_schedule_day"] = self.day.currentText()
        self._config["email_schedule_time"] = self.time.time().toString("HH:mm")
        self.settings_changed.emit()

    # --------------------------------------------------------------- schedule

    def enable_schedule(self, *, runner=None) -> str | None:
        """Register the weekly task. Reports the real outcome, never an assumed one."""
        from wtr.notify.schedule import ScheduleError, register_weekly

        if not self.schedule_recipient_list():
            self.schedule_status.setText(
                "Add at least one weekly recipient before scheduling")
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

        Deliberately not cached: a panel showing what it last registered would keep
        claiming a schedule exists after the task was deleted elsewhere.

        `now` is a seam so the checked-at stamp is testable.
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

    # ------------------------------------------------------------- validation

    def validate_setup(self, *, runner=None, probe=None, now=None) -> list[tuple[bool, str]]:
        """Check every link in the weekly chain and report each one.

        Runs the checks that would otherwise only fail at 09:00 on a Monday with
        nobody watching: are there recipients, do they look like addresses, can
        Outlook actually be driven, does the task exist, and does the command it
        would run still point at something on disk.

        Returns [(ok, message)] and also renders it, so a test reads the same
        result the user sees. `probe` is the Outlook seam -- the default creates a
        draft and deletes it without sending.
        """
        results: list[tuple[bool, str]] = []

        weekly = self.schedule_recipient_list()
        results.append((bool(weekly),
                        f"{len(weekly)} weekly recipient(s)" if weekly
                        else "no weekly recipients — the task would send to nobody"))
        bad = [a for a in weekly + self.recipient_list() if "@" not in a]
        results.append((not bad,
                        "every address contains @" if not bad
                        else f"does not look like an address: {', '.join(bad)}"))

        ok, detail = _probe_outlook(probe)
        results.append((ok, detail))

        from wtr.notify.schedule import command_for_run, task_status
        try:
            status = task_status(runner=runner)
        except Exception as exc:                   # noqa: BLE001 - reported
            status = None
            results.append((False, f"could not ask Windows about the task: {exc}"))
        else:
            results.append((status is not None,
                            f"weekly task exists ({status})" if status
                            else "no weekly task registered yet — press "
                                 "Enable weekly email"))

        command = command_for_run()
        target = command.split('"')[1] if '"' in command else command
        from pathlib import Path
        exists = Path(target).exists()
        results.append((exists,
                        f"the task would run {Path(target).name}" if exists
                        else f"the task would run {target}, which does not exist"))

        stamp = (now or datetime.now)().strftime("%H:%M:%S")
        lines = [f"{'OK  ' if ok else 'FAIL'} {message}" for ok, message in results]
        self.validation_status.setText(f"checked {stamp}\n" + "\n".join(lines))
        return results


def _probe_outlook(probe=None) -> tuple[bool, str]:
    """Can Outlook actually be driven? Creates a draft and deletes it, sending nothing.

    Worth doing for real rather than assuming: Outlook COM needs an interactive
    session, and the failure mode this catches is a weekly task that registers
    happily and then cannot send.
    """
    if probe is not None:
        return probe()
    try:                                            # pragma: no cover - needs Outlook
        import win32com.client

        outlook = win32com.client.Dispatch("Outlook.Application")
        item = outlook.CreateItem(0)
        item.Delete()
        return True, "Outlook responded (a draft was created and discarded)"
    except Exception as exc:                        # pragma: no cover - env-specific
        return False, f"Outlook could not be started: {type(exc).__name__}: {exc}"


def _addresses(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


def _hint(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setObjectName("headerSubtitle")
    return label


def _left(widget: QWidget) -> QHBoxLayout:
    """A button at its natural width instead of stretched across the window."""
    row = QHBoxLayout()
    row.addWidget(widget)
    row.addStretch(1)
    return row


def _row(layout) -> QWidget:
    holder = QWidget()
    holder.setLayout(layout)
    return holder


def _wrapped(text: str) -> QLabel:
    """Kept for callers outside this module."""
    return _hint(text)
