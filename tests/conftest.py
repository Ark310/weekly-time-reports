"""Shared pytest fixtures for the desktop GUI.

QT_QPA_PLATFORM must be set to "offscreen" *before* PySide6 is imported
anywhere in the process -- once Qt's platform plugin has picked a display
backend it cannot be swapped out afterwards, and no test in this project may
open a real window. This works because pytest always imports a directory's
conftest.py before it imports any test module in that directory, so the
environment variable below is set before wtr.gui.worker (or anything else
that imports PySide6) gets a chance to import it first.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


# Held at module scope so the QApplication is not garbage-collected while Qt
# still owns live C++ widgets. Without this, the suite passed but segfaulted
# during interpreter shutdown -- harmless to the exit code today, but a crash on
# exit is exactly the noise that hides a real one later.
_APP: QApplication | None = None


@pytest.fixture(scope="session")
def qapp():
    """One QApplication for the whole test session.

    PySide6 raises if a second QApplication is constructed in the same
    process, so this is session-scoped rather than per-test, and it reuses
    an existing instance if one is already alive rather than assuming it is
    always the first fixture to run.
    """
    global _APP
    _APP = QApplication.instance() or QApplication([])
    yield _APP


@pytest.fixture(autouse=True)
def _no_modal_dialogs(monkeypatch):
    """Never let a modal dialog block the suite.

    QMessageBox.critical/warning/information block waiting for a click, so a test
    that triggers an unexpected error dialog hangs forever instead of failing --
    which is exactly what happened while writing the Run-path tests, costing a
    two-minute timeout with no error message to read.
    """
    from PySide6.QtWidgets import QMessageBox

    for name in ("critical", "warning", "information", "question", "about"):
        monkeypatch.setattr(QMessageBox, name,
                            staticmethod(lambda *a, **k: None), raising=False)


@pytest.fixture(autouse=True)
def _close_widgets_after_each_test():
    """Destroy every top-level widget a test created, while the QApplication is
    still alive.

    Qt destroys C++ objects in an order Python's garbage collector does not
    control, so widgets surviving until interpreter shutdown are torn down after
    the QApplication has gone -- which segfaults.
    """
    yield
    app = QApplication.instance()
    if app is None:
        return
    # close() only -- deliberately NOT deleteLater(). deleteLater schedules the
    # C++ object for deletion while the Python wrapper is still referenced by the
    # test's local variable, and the later collection of that wrapper double-frees
    # and segfaults the interpreter on exit. Letting Qt's parent-child ownership
    # and Python's refcounting agree avoids it.
    for widget in list(app.topLevelWidgets()):
        widget.close()
    app.processEvents()
