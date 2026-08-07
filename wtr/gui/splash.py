"""Branded startup splash.

Shown while the roster loads — 78 members off disk plus the settings — so the
first thing the user sees is the product rather than a blank frame.

The one rule that matters: **the splash must never outlive a failed startup.**
If `MainWindow.__init__` raises while the splash is up, closing it has to happen
before the error surfaces, or the user is left staring at a branded rectangle with
no window, no error and no way forward. `startup_splash()` is a context manager for
exactly that reason.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from wtr import __version__

if TYPE_CHECKING:                       # pragma: no cover - typing only
    from PySide6.QtWidgets import QSplashScreen

WIDTH = 460
HEIGHT = 196          # tight to the content; the bottom strip is the status line
LOGO_HEIGHT = 54


def build_splash() -> QSplashScreen:
    """A splash pixmap painted with the logo, product name and version."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
    from PySide6.QtWidgets import QSplashScreen

    from wtr.gui import assets, palette

    canvas = QPixmap(WIDTH, HEIGHT)
    canvas.fill(QColor("#ffffff"))

    painter = QPainter(canvas)
    try:
        # Brand rule down the left edge rather than a filled panel: the logo's ink
        # is dark navy and needs a light ground to read against, the same reason
        # the main window's header is light.
        painter.fillRect(0, 0, 6, HEIGHT, QColor(palette.BRAND))

        logo_file = assets.logo_path()
        y = 34
        if logo_file is not None:
            logo = QPixmap(str(logo_file))
            if not logo.isNull():
                scaled = logo.scaledToHeight(
                    LOGO_HEIGHT, Qt.TransformationMode.SmoothTransformation)
                painter.drawPixmap(34, y, scaled)
                y += scaled.height() + 22

        painter.setPen(QColor(palette.BRAND_DEEP))
        painter.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        painter.drawText(34, y + 20, "Weekly Time Ledger")

        painter.setPen(QColor("#5a6070"))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawText(34, y + 44, f"Version {__version__}")
    finally:
        painter.end()

    splash = QSplashScreen(canvas)
    splash.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
    return splash


def show_status(splash: QSplashScreen | None, message: str) -> None:
    """Update the splash's status line, if there is a splash at all.

    Tolerates None so callers need no branching — the CLI and the tests construct
    no splash, and a status update must never be the thing that breaks them.
    """
    if splash is None:
        return
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor

    splash.showMessage(
        message,
        int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom),
        QColor("#5a6070"))
    _process_events()


@contextmanager
def startup_splash(enabled: bool = True):
    """Show a splash for the duration of the block, always closing it.

    Yields the splash, or None when disabled. The `finally` is the whole point: a
    splash left on screen after MainWindow.__init__ raises leaves a branded
    rectangle with no window behind it and no error visible.
    """
    splash = None
    if enabled:
        splash = build_splash()
        splash.show()
        _process_events()
    try:
        yield splash
    finally:
        if splash is not None:
            splash.close()
            _process_events()


def _process_events() -> None:
    """Paint pending changes. A splash that never repaints is a grey box."""
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is not None:
        app.processEvents()
