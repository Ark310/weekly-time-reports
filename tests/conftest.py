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

import hashlib
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


# Held at module scope so the QApplication is not garbage-collected while Qt
# still owns live C++ widgets. Without this, the suite passed but segfaulted
# during interpreter shutdown -- harmless to the exit code today, but a crash on
# exit is exactly the noise that hides a real one later.
_APP: QApplication | None = None


@pytest.fixture(scope="session", autouse=True)
def _qapplication_first():
    """Create the QApplication before anything else can create a QGuiApplication.

    autouse and session-scoped on purpose. `wtr.report.pdf_writer._ensure_qt_app()`
    creates a QGuiApplication when no application instance exists, because
    QPdfWriter crashes without one. In a full-suite run test_cli's --pdf test fires
    before the GUI tests and did exactly that -- after which the qapp fixture found
    that instance via QApplication.instance() and handed back a QGuiApplication,
    and the first QWidget built on it **hard-crashed the interpreter** (exit 127,
    output truncated mid-run). Every GUI file passed in isolation, which is what
    made it look like a hang rather than an ordering bug.

    Constructing the QApplication first means every later _ensure_qt_app() reuses
    it, and widgets always have the application type they require.
    """
    global _APP
    _APP = QApplication.instance() or QApplication([])
    yield _APP


@pytest.fixture(scope="session")
def qapp(_qapplication_first):
    """One QApplication for the whole test session.

    PySide6 raises if a second QApplication is constructed in the same
    process, so this is session-scoped rather than per-test, and it reuses
    an existing instance if one is already alive rather than assuming it is
    always the first fixture to run.
    """
    return _qapplication_first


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
def _close_widgets_after_each_test(_never_touch_the_real_home):
    """Destroy every top-level widget a test created, while the QApplication is
    still alive.

    Qt destroys C++ objects in an order Python's garbage collector does not
    control, so widgets surviving until interpreter shutdown are torn down after
    the QApplication has gone -- which segfaults.

    Depends on `_never_touch_the_real_home` purely for ORDERING, and the argument
    must stay even though it is unused. Same-scope autouse fixtures are set up in
    declaration order and finalised in reverse, so without this dependency the home
    patch was undone BEFORE the widgets closed -- and `MainWindow.closeEvent` saves
    the roster. Closing a window whose state had been loaded from an empty temp home
    therefore wrote the 57-entry seed over the operator's real 80-member roster,
    which is precisely how it was destroyed. Requesting the fixture makes the patch
    outlive every close() below.
    """
    yield
    app = QApplication.instance()
    if app is None:
        return
    # A test that only wrote a PDF gets a QGuiApplication, not a QApplication --
    # wtr.report.pdf_writer creates one because QPdfWriter crashes without an
    # application instance. QGuiApplication has no topLevelWidgets(), so asking
    # for it unconditionally turned a passing CLI test into an AttributeError.
    top_level = getattr(app, "topLevelWidgets", None)
    if top_level is None:
        return
    # close() only -- deliberately NOT deleteLater(). deleteLater schedules the
    # C++ object for deletion while the Python wrapper is still referenced by the
    # test's local variable, and the later collection of that wrapper double-frees
    # and segfaults the interpreter on exit. Letting Qt's parent-child ownership
    # and Python's refcounting agree avoids it.
    for widget in list(top_level()):
        widget.close()
    app.processEvents()

@pytest.fixture(autouse=True)
def _never_touch_the_real_home(tmp_path, monkeypatch):
    """Point `Path.home()` at a temp directory for EVERY test in the suite.

    This is damage control for something that actually happened. `test_cli.py` had
    its own `isolated_home` fixture, but a test in `test_gui_widgets.py` called
    `config_store.save()` and `cli.run()` -- which do `save_roster()` on every run --
    with the REAL home in place. It overwrote the operator's live
    `~/.contoso/wtr_settings.json` (their email recipients became the test's
    "user@contoso.example") and their hand-curated 80-member roster, 29 exclusions and all.
    They lost that work twice and had to redo it.

    Per-module isolation was never enough: any new test, in any file, that reaches a
    store function is one forgotten fixture away from doing it again. This makes the
    real store unreachable from the suite by construction, so the mistake cannot be
    repeated. A test that genuinely needs to see real data must read it explicitly
    rather than rely on `Path.home()`.
    """
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))


@pytest.fixture(scope="session", autouse=True)
def _real_store_must_survive_the_suite():
    """Fail the run if anything in it wrote to the operator's real `~/.contoso`.

    `_never_touch_the_real_home` is the guard; this is the alarm on the guard. It
    exists because the guard was silently defeated once already -- by fixture
    teardown ORDER, not by a missing patch -- and the only evidence was the
    operator discovering their curated roster replaced by the seed, days of work
    gone, twice.

    A hash comparison catches that in the same run that causes it. The real home is
    captured through `Path.home.__func__`, before any test can patch it, and the
    check reports rather than restores: silently putting the file back would hide
    the very bug this is here to surface.
    """
    real_home = Path(*Path.home().parts)          # resolved now, while unpatched
    store = real_home / ".contoso"
    # Every file the app persists. wtr_holidays.json joined the list the moment
    # a store started writing it -- a canary that watches two of three files
    # gives exactly the false assurance it exists to prevent.
    watched = ("wtr_roster.json", "wtr_settings.json", "wtr_holidays.json")

    def snapshot() -> dict[str, str | None]:
        return {
            name: (hashlib.sha256((store / name).read_bytes()).hexdigest()
                   if (store / name).is_file() else None)
            for name in watched
        }

    before = snapshot()
    yield
    changed = [name for name, digest in snapshot().items() if digest != before[name]]
    if changed:                                   # pragma: no cover - the alarm
        pytest.fail(
            "The test suite modified the real store at "
            f"{store}: {', '.join(changed)}. Some test reached a store function "
            "with the real Path.home() in place -- see _never_touch_the_real_home "
            "and its ordering dependency in _close_widgets_after_each_test.",
            pytrace=False)
