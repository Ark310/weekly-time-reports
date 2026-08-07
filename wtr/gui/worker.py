"""The worker thread: portal -> engine -> workbook, off the GUI thread.

`run_pipeline()` is the whole pipeline as a plain function with no PySide6
import anywhere in it. An injected `fetcher` stands in for the real portal
pull (`wtr.cli._default_fetcher` by default), so the entire portal-to-
workbook path is testable with no browser and no display attached.
`PortalWorker` is a thin `QObject` wrapper: the one thing `run_pipeline`
cannot do for itself is turn a progress callback and a raised exception into
Qt signals, and that is all it does. It holds no pipeline logic of its own --
if a defect ever seems to need a fix here, that is the sign the fix belongs
in `run_pipeline` instead.

**WorkbookLocked propagation.** `run_pipeline` never catches `WorkbookLocked`
(`wtr.report.excel_writer`), or anything else `write_workbook` raises -- it
propagates with its original type and message untouched, so a caller with no
Qt in the loop (a test, a future non-GUI caller) can `except WorkbookLocked`
precisely, exactly as it could catch it straight out of `write_workbook`.
`PortalWorker.run()` catches `Exception` broadly, because an exception
escaping a QThread slot terminates the thread silently and leaves the UI
showing a spinner forever -- but what it emits is `str(exc)`, which for
`WorkbookLocked` *is* the actionable message ("...close it in Excel and
retry..."), not a generic flattening. The Qt signal boundary can only carry
a string either way; this choice keeps that string worth reading.

**No secret ever reaches a progress label.** Every label passed to
`progress` is a fixed step name, or an offset into `build_report`'s own step
count -- never a dump of `request.settings`, which is the only path a stray
password-shaped key could take into a message that spec §7 makes
copy/saveable.

**Roster reconciliation is deliberately out of scope here.** `fetcher`
returns the portal's user list alongside everything else, matching
`wtr.cli._default_fetcher`'s 7-tuple, but `run_pipeline` does not reconcile
it against the roster the way `wtr.cli.run` does for the CLI. That
reconciliation is `wtr.gui.state.AppState.merge_portal_users`'s job, done
deliberately by the user reviewing the roster editor -- a report run must
not have the side effect of silently rewriting the roster file while the
user might have it open for editing.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from wtr.cli import _default_fetcher, output_path
from wtr.core.assemble import HISTORY_WINDOW_COUNT, build_report
from wtr.core.model import RosterEntry, Settings, WeeklyReport
from wtr.report.excel_writer import write_workbook

FETCH_STEP_LABEL = "Fetching from the portal"
WRITE_STEP_LABEL = "Writing the workbook"

# One continuous progress scale for the whole run: the fetch, build_report's
# own current-week-plus-history-windows count, and the workbook write.
_TOTAL_STEPS = 1 + (1 + HISTORY_WINDOW_COUNT) + 1

_Fetcher = Callable[[Mapping[str, object], date, date], tuple]
_Progress = Callable[[str, int, int], None]


@dataclass(frozen=True)
class RunRequest:
    """Everything one report run needs, snapshotted at construction time.

    `roster` and `selected` are `AppState`'s live working state at the
    moment the user clicked Run. Declaring this dataclass frozen is not
    enough on its own to make it safe to hand to a worker thread --
    `frozen=True` only stops *this* object's own fields from being
    reassigned, it does nothing about the caller mutating a shared list or
    set out from under a thread that is still reading it. `__post_init__`
    below copies both into immutable containers so the hand-off across the
    thread boundary is a genuine snapshot, not a live shared reference.
    """

    monday: date
    today: date
    settings: Mapping[str, object]
    roster: Sequence[RosterEntry]
    selected: Sequence[str]
    output_root: Path

    def __post_init__(self) -> None:
        object.__setattr__(self, "roster", tuple(self.roster))
        object.__setattr__(self, "selected", frozenset(self.selected))
        object.__setattr__(self, "output_root", Path(self.output_root))


@dataclass(frozen=True)
class RunResult:
    """What one successful run produced. Crosses back over the thread
    boundary via `PortalWorker.finished`, so `records` is snapshotted into a
    tuple the same way `RunRequest` snapshots its own inputs."""

    report: WeeklyReport
    records: Sequence[Mapping[str, object]]
    output_path: Path
    # The inputs this report was built from, so the window can cache the run and
    # rebuild it on the next launch without touching the portal. Optional, because
    # a result restored FROM that cache has nothing new to cache.
    snapshot: Mapping[str, object] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "records", tuple(self.records))


def _settings_from_cfg(cfg: Mapping[str, object]) -> Settings:
    """Rebuild the engine's Settings from the raw config dict -- the same
    five fields `wtr.cli.run` (cli.py) and `AppState._load_settings`
    (gui/state.py) both rebuild from. Tolerant `.get()` with defaults,
    matching `AppState`'s precedent rather than `cli.run`'s strict indexing,
    since a caller-built dict (a test fixture, a future caller that never
    went through `config.load()`) is not guaranteed to carry every key.
    """
    defaults = Settings()
    return Settings(
        regular_days_baseline=float(
            cfg.get("regular_days_baseline", defaults.regular_days_baseline)),
        standard_hours=float(cfg.get("standard_hours", defaults.standard_hours)),
        half_day_weight=float(cfg.get("half_day_weight", defaults.half_day_weight)),
        red_threshold=float(cfg.get("red_threshold", defaults.red_threshold)),
        holiday_locations=frozenset(
            cfg.get("holiday_locations") or defaults.holiday_locations),
    )


def _wrap_with_step(step: str, exc: Exception) -> Exception:
    """Return an exception carrying `step` in its message, preserving the
    original type wherever its constructor accepts a single string -- true
    for every exception this project's fetchers raise, builtins included,
    and for WorkbookLocked. Falls back to RuntimeError only if reconstructing
    the original type itself raises, so a step-name annotation never fails
    with a second, unrelated exception."""
    try:
        return type(exc)(f"{step}: {exc}")
    except Exception:
        return RuntimeError(f"{step}: {exc}")


def run_pipeline(
    request: RunRequest,
    *,
    fetcher: _Fetcher,
    progress: _Progress | None = None,
) -> RunResult:
    """Portal -> engine -> workbook. No PySide6 import anywhere in this
    function -- that absence is what makes it testable with no browser and
    no display attached. See the module docstring for the WorkbookLocked
    and progress-label contracts this function is bound by.

    `fetcher(request.settings, request.monday, request.today)` must return
    the 7-tuple `wtr.cli._default_fetcher` does: (rows, prior_rows, leaves,
    calendar_entries, users, deviations, records). `users` is accepted and
    intentionally unused here -- see the module docstring's note on roster
    reconciliation being out of scope for this function.
    """
    def notify(label: str, done: int, total: int) -> None:
        if progress is not None:
            progress(label, done, total)

    notify(FETCH_STEP_LABEL, 0, _TOTAL_STEPS)
    try:
        (rows, prior_rows, leaves, calendar_entries, _users,
         fetch_deviations, records) = fetcher(
            request.settings, request.monday, request.today)
    except Exception as exc:
        raise _wrap_with_step("fetching from the portal", exc) from exc

    def _forward_build_progress(label: str, done: int, total: int) -> None:
        # Offset by the fetch step already counted above, so the whole run
        # shares one continuous scale instead of resetting partway through.
        notify(label, 1 + done, _TOTAL_STEPS)

    settings = _settings_from_cfg(request.settings)
    report = build_report(
        ledger_rows=rows, leaves=leaves, calendar_entries=calendar_entries,
        roster=request.roster, selected=request.selected, monday=request.monday,
        settings=settings, prior_ledger_rows=prior_rows,
        progress=_forward_build_progress,
    )
    report.deviations.extend(fetch_deviations)

    notify(WRITE_STEP_LABEL, _TOTAL_STEPS - 1, _TOTAL_STEPS)
    target = output_path(request.output_root, report.window)
    # WorkbookLocked (and anything else write_workbook raises) propagates
    # exactly as raised -- see the module docstring.
    written = write_workbook(report, target, raw_records=records)

    # Carried back so the window can cache this run and rebuild it on next
    # launch. Kept as plain inputs, not a finished report: rebuilding through
    # build_report means a restored report is what today's code computes rather
    # than remembered numbers that could disagree with it.
    snapshot = {
        "monday": request.monday, "today": request.today,
        "ledger_rows": rows, "leaves": leaves,
        "calendar_entries": calendar_entries, "roster": request.roster,
        "selected": request.selected, "settings": settings, "records": records,
    }
    return RunResult(report=report, records=records, output_path=written,
                     snapshot=snapshot)


class PortalWorker(QObject):
    """Thin QObject wrapper around `run_pipeline`, meant to live on a
    QThread. Holds no pipeline logic of its own -- see the module docstring.

    `run()` is the slot a QThread's `started` signal should connect to.
    """

    progress = Signal(str, int, int)
    finished = Signal(object)          # RunResult
    failed = Signal(str)

    def __init__(
        self,
        request: RunRequest,
        *,
        fetcher: _Fetcher | None = None,
    ) -> None:
        super().__init__()
        self._request = request
        self._fetcher = fetcher if fetcher is not None else _default_fetcher

    @Slot()
    def run(self) -> None:
        """Never let an exception escape this slot: on a QThread, that
        terminates the thread and leaves the UI showing a spinner forever
        with nothing to tell the user why. Every failure -- a portal error,
        a WorkbookLocked, anything else -- becomes failed(str(exc))
        instead."""
        try:
            result = run_pipeline(
                self._request, fetcher=self._fetcher, progress=self.progress.emit)
        except Exception as exc:                  # noqa: BLE001 - see docstring
            self.failed.emit(str(exc))
            return
        self.finished.emit(result)
