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


@pytest.fixture(scope="session")
def qapp():
    """One QApplication for the whole test session.

    PySide6 raises if a second QApplication is constructed in the same
    process, so this is session-scoped rather than per-test, and it reuses
    an existing instance if one is already alive rather than assuming it is
    always the first fixture to run.
    """
    app = QApplication.instance() or QApplication([])
    yield app
