"""Entry point: `python -m wtr.gui`, and the frozen exe's entry point.

Because PyInstaller builds this file, the exe must answer to the CLI as well as
open the window: `schedule.command_for_run()` registers
`"<exe>" --headless-email` as the weekly task's command, and this module used to
ignore `sys.argv` completely. The scheduled task would therefore have opened the
GUI every Monday morning and never sent anything.
"""
from __future__ import annotations

import sys


LOG_NAME = "headless.log"


def _crash_log():
    """Append-mode handle on the headless log, for output that must not vanish.

    This log is the only record an unattended weekly run leaves behind.
    """
    from datetime import datetime
    from pathlib import Path

    log = Path.home() / ".contoso" / LOG_NAME
    log.parent.mkdir(parents=True, exist_ok=True)
    stream = log.open("a", encoding="utf-8", buffering=1)
    stream.write(f"\n=== {datetime.now().isoformat(timespec='seconds')} "
                 f"{' '.join(sys.argv[1:])} ===\n")
    return stream


def _windowed_stream_guard() -> None:
    """Give the CLI somewhere to print when a windowed build has no streams.

    PyInstaller's windowed mode *can* leave `sys.stdout`/`sys.stderr` as None, and
    `wtr.cli` prints throughout. Unguarded that dies on the first `print` with an
    AttributeError nobody would ever see.

    Measured on this build the streams were NOT None, so this returns early -- the
    crash that exposed the routing bug was an unrelated TypeError, not a stream
    problem. Kept because whether PyInstaller supplies usable streams varies with
    version and build flags, and the cost of being wrong is a silent weekly failure.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    stream = _crash_log()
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
        # `wtr.cli.run` is the entry that takes argv; `wtr.cli.main` takes none and
        # reads sys.argv itself. Calling main(argv) raised "main() takes 0
        # positional arguments but 1 was given" -- and the frozen exe was the only
        # thing that caught it, because the test for this stubbed wtr.cli.main with
        # a fake that accepted an argument.
        from wtr.cli import run as cli_run
        try:
            return cli_run(argv)
        except SystemExit:
            raise                       # argparse's --help and friends
        except BaseException:
            # A windowed PyInstaller build turns any escaping exception into a
            # MODAL "Unhandled exception in script" dialog. For the weekly task
            # that is the worst possible outcome: it blocks forever behind a box
            # nobody is logged in to see, so the run neither finishes nor fails.
            # Record it and exit non-zero, which Task Scheduler can actually show.
            import traceback
            traceback.print_exc(file=_crash_log())
            return 1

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
