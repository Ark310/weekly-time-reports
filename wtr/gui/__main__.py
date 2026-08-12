"""Entry point: `python -m wtr.gui`, and the frozen exe's entry point.

Because PyInstaller builds this file, the exe must answer to the CLI as well as
open the window: `schedule.command_for_run()` registers
`"<exe>" --headless-email` as the weekly task's command, and this module used to
ignore `sys.argv` completely. The scheduled task would therefore have opened the
GUI every Monday morning and never sent anything.
"""
from __future__ import annotations

import sys


def _windowed_stream_guard() -> None:
    """Give the CLI somewhere to print inside a windowed build.

    PyInstaller's windowed mode leaves `sys.stdout`/`sys.stderr` as None, and
    `wtr.cli` prints. Unguarded, the weekly task would die on its first `print`
    with an AttributeError nobody would ever see.

    Pointed at a log file rather than a null sink, because this is the only record
    an unattended run leaves behind.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    from datetime import datetime
    from pathlib import Path

    log = Path.home() / ".contoso" / "headless.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    stream = log.open("a", encoding="utf-8", buffering=1)
    stream.write(f"\n=== {datetime.now().isoformat(timespec='seconds')} "
                 f"{' '.join(sys.argv[1:])} ===\n")
    if sys.stdout is None:
        sys.stdout = stream
    if sys.stderr is None:
        sys.stderr = stream


def wants_cli(argv) -> bool:
    """True when these arguments mean "run the CLI, not open the window".

    Any option at all counts: the window takes none of its own, and nothing that
    double-clicks the exe passes arguments.
    """
    return any(str(arg).startswith("-") for arg in argv)


def main() -> int:
    argv = sys.argv[1:]
    if wants_cli(argv):
        _windowed_stream_guard()
        from wtr.cli import main as cli_main
        return cli_main(argv)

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
