"""Register a weekly Windows Task Scheduler job that runs and emails the report.

**The task must run only when the user is logged on.** Outlook COM needs an
interactive session, so a task configured to run while logged out would fail every
single week — and fail quietly, because there is nobody watching. `schtasks` is
therefore invoked *without* `/RU SYSTEM` and without stored credentials, which is
what makes it an interactive-only task. The user confirmed a logged-on machine is
acceptable.

`runner` is the seam. Tests inject a fake; **no test creates, deletes or queries a
real scheduled task.** The default runner is the only code that shells out.

The executable path is always quoted. This project lives under
"…/OneDrive/Documents/Weekly Time Reports" —
spaces everywhere — and an unquoted path is the classic way a scheduled task
registers happily and then fails to start with no useful message.
"""
from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

TASK_NAME = "ContosoWeeklyTimeLedger"

DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")


@dataclass(frozen=True)
class RunnerResult:
    """What a `schtasks` invocation returned."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


Runner = Callable[[Sequence[str]], RunnerResult]


class ScheduleError(Exception):
    """A schtasks invocation failed."""


def _subprocess_runner(argv: Sequence[str]) -> RunnerResult:
    completed = subprocess.run(list(argv), capture_output=True, text=True,
                               timeout=60)
    return RunnerResult(completed.returncode, completed.stdout, completed.stderr)


def command_for_run() -> str:
    """The command the scheduled task executes, fully quoted.

    Prefers the frozen executable when running from a PyInstaller bundle,
    otherwise the interpreter plus `-m wtr --headless-email`. Both paths contain
    spaces on this machine, so both are quoted.
    """
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable)}" --headless-email'
    return f'"{Path(sys.executable)}" -m wtr --headless-email'


def register_weekly(
    *, day: str = "MON", time: str = "09:00", name: str = TASK_NAME,
    runner: Runner | None = None,
) -> str:
    """Create or replace the weekly task. Returns the task name.

    Raises ScheduleError on a non-zero exit rather than reporting success — a UI
    that claims a schedule exists when registration failed is worse than one that
    says nothing, because nobody discovers it until a week of reports is missing.
    """
    day = day.upper()
    if day not in DAYS:
        raise ValueError(f"day must be one of {DAYS}, got {day!r}")
    if not _looks_like_time(time):
        raise ValueError(f"time must be HH:MM, got {time!r}")

    argv = [
        "schtasks", "/Create", "/TN", name,
        "/TR", command_for_run(),
        "/SC", "WEEKLY", "/D", day, "/ST", time,
        # LIMITED, and no /RU SYSTEM and no stored password: that combination is
        # what makes this an interactive, logged-on-only task. Outlook COM cannot
        # run in a logged-out session, so any other configuration fails silently
        # every week.
        "/RL", "LIMITED",
        "/F",                                   # replace an existing task
    ]
    result = (runner or _subprocess_runner)(argv)
    if result.returncode != 0:
        raise ScheduleError(
            f"schtasks /Create failed (exit {result.returncode}): "
            f"{(result.stderr or result.stdout).strip()}")
    return name


def unregister(name: str = TASK_NAME, *, runner: Runner | None = None) -> None:
    """Remove the task. Idempotent: absent is the desired end state either way."""
    result = (runner or _subprocess_runner)(
        ["schtasks", "/Delete", "/TN", name, "/F"])
    if result.returncode == 0:
        return
    combined = f"{result.stdout} {result.stderr}".lower()
    if "cannot find" in combined or "does not exist" in combined:
        return                                  # already gone
    raise ScheduleError(
        f"schtasks /Delete failed (exit {result.returncode}): "
        f"{(result.stderr or result.stdout).strip()}")


def task_status(name: str = TASK_NAME, *, runner: Runner | None = None) -> str | None:
    """The task's reported status, or None when no such task exists.

    The UI asks this rather than remembering what it registered, so a task deleted
    outside the app is reported honestly instead of shown as still scheduled.
    """
    result = (runner or _subprocess_runner)(
        ["schtasks", "/Query", "/TN", name, "/FO", "LIST"])
    if result.returncode != 0:
        return None
    for line in result.stdout.splitlines():
        if line.lower().startswith("status:"):
            return line.split(":", 1)[1].strip()
    return "Unknown"


def _looks_like_time(value: str) -> bool:
    parts = value.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return False
    hours, minutes = int(parts[0]), int(parts[1])
    return 0 <= hours <= 23 and 0 <= minutes <= 59
