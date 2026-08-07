"""Entry point: `python -m wtr.gui`."""
from __future__ import annotations

import sys


def main() -> int:
    from PySide6.QtWidgets import QApplication

    from wtr import __version__
    from wtr.gui import assets, palette
    from wtr.gui.main_window import MainWindow
    from wtr.gui.splash import show_status, startup_splash

    app = QApplication(sys.argv)
    app.setApplicationName("Contoso Weekly Time Ledger")
    app.setApplicationVersion(__version__)
    app.setStyleSheet(palette.stylesheet())

    icon_file = assets.icon_path()
    if icon_file is not None:
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(icon_file)))

    # The splash is closed by the context manager on the way out, including when
    # MainWindow.__init__ raises -- otherwise a startup failure leaves a branded
    # rectangle on screen with no window and no error behind it.
    with startup_splash() as splash:
        show_status(splash, "Loading roster and settings…")
        window = MainWindow()
        show_status(splash, "Ready")
        window.resize(1400, 880)
        window.show()

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
