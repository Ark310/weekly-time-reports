"""Entry point: `python -m wtr.gui`."""
from __future__ import annotations

import sys


def main() -> int:
    from PySide6.QtWidgets import QApplication

    from wtr.gui import assets, palette
    from wtr.gui.main_window import MainWindow

    app = QApplication(sys.argv)
    app.setApplicationName("Contoso Weekly Time Ledger")
    app.setStyleSheet(palette.stylesheet())

    icon_file = assets.icon_path()
    if icon_file is not None:
        from PySide6.QtGui import QIcon
        app.setWindowIcon(QIcon(str(icon_file)))

    window = MainWindow()
    window.resize(1280, 820)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
