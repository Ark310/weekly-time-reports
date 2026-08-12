from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from wtr.portal.ledger import (
    REPORT_LAST_YEAR, REPORT_YTD, needs_last_year, parse_ledger_csv,
)

FIXTURE = Path(__file__).parent / "fixtures" / "portal" / "ledger_export.csv"


def test_parse_reads_the_real_export_header_by_name():
    rows, devs = parse_ledger_csv(FIXTURE)
    users = sorted(r.user for r in rows)
    assert users == ["dallas.brooks", "tremont", "xavier", "yardley"]


def test_parse_converts_the_iso_task_date():
    rows, _ = parse_ledger_csv(FIXTURE)
    dallas = next(r for r in rows if r.user == "dallas.brooks")
    assert dallas.day == date(2026, 1, 26)
    assert dallas.duration == pytest.approx(5.48)


def test_a_literal_null_duration_is_flagged_and_counted_as_zero():
    """The February export really does contain the string 'null' in DURATION.
    It must be visible, not silently become a zero."""
    rows, devs = parse_ledger_csv(FIXTURE)
    tremont = next(r for r in rows if r.user == "tremont")
    assert tremont.duration == pytest.approx(0.0)
    assert any(d.kind == "bad_duration" and "tremont" in d.subject for d in devs)


def test_parse_returns_the_raw_records_for_the_export_sheet():
    """The workbook keeps the raw rows for traceability, so the parser must
    surface them, not just the typed LedgerRows."""
    from wtr.portal.ledger import read_raw_records
    records = read_raw_records(FIXTURE)
    assert len(records) == 4
    assert records[0]["UserName"] == "dallas.brooks"
    assert "DURATION" in records[0]


def test_columns_are_read_by_name_so_a_reordered_export_still_parses(tmp_path):
    """The only guard that read_raw_records has not grown a positional read.

    csv.DictReader already keys by header name, but real exports have shown
    14, 16 and 18 columns with different extra fields (Department, Team_Lead,
    Column1), so this pins the behaviour with a header order that differs
    from the canonical export. UserName, TASK_DATE and DURATION are moved to
    different positions than the canonical header AND given values that are
    exactly what a canonical-order positional read would put in Client,
    SupportCategory and TASK_DATE respectively -- so a regression to reading
    by position produces a bad_task_date deviation and drops the row instead
    of accidentally passing. Verified live: temporarily rewriting
    read_raw_records to zip a hardcoded canonical header against csv.reader
    rows made this test fail (0 rows, one bad_task_date deviation) before the
    change was reverted.
    """
    header = ("UserName,TASK_DATE,DURATION,Client,SupportId,TfsId,SupportDesc,"
              "TimeDesc,SupportCategory,TimeTask,BILLABLE,DONOT_BILL,ID,"
              "AssignedTo,CSQAOwner,CategoryBillable")
    row = ("xavier,2026-01-31T00:00:00,4.5,ClientC,68157,13930,Integration scripts,"
           "Coding,Config Script,Coding,YES,False,487018,xavier,reviewer-b,False")
    path = tmp_path / "reordered.csv"
    path.write_text(header + "\n" + row + "\n", encoding="utf-8-sig")

    rows, devs = parse_ledger_csv(path)
    assert devs == []
    assert len(rows) == 1
    assert rows[0].user == "xavier"
    assert rows[0].day == date(2026, 1, 31)
    assert rows[0].duration == pytest.approx(4.5)


def test_needs_last_year_compares_against_the_year_the_run_happens_in():
    """The reference year is today's, not the target week's.

    "YTD" is year-to-date as the PORTAL sees it, so the YTD export holds only
    rows from the calendar year the run happens in. Comparing the target week
    against its own year can never be true for a past year, which is how an
    all-zero report with zero deviations was produced.
    """
    # Same-year runs: only January needs Last Year stitched in.
    assert needs_last_year(date(2026, 1, 26), date(2026, 2, 4)) is False
    assert needs_last_year(date(2026, 1, 12), date(2026, 2, 4)) is True
    assert needs_last_year(date(2026, 1, 5), date(2026, 2, 4)) is True
    assert needs_last_year(date(2026, 7, 6), date(2026, 8, 4)) is False


def test_needs_last_year_is_true_for_any_target_week_in_a_previous_year():
    """A past --week is the case the original check could never detect.

    `--week 2025-11-10` run in 2026 pulled ONLY the 2026 YTD report, which holds
    no 2025 rows. The export is non-empty so the empty-export guard never fired,
    and every member came out at H=0.00 with the escalation column lit and no
    deviation printed.
    """
    assert needs_last_year(date(2025, 11, 10), date(2026, 8, 4)) is True
    assert needs_last_year(date(2025, 6, 2), date(2026, 8, 4)) is True


def test_needs_last_year_is_true_for_a_december_week_run_in_january():
    """The DEFAULT path every January, which makes this the likeliest failure.

    A run on 2027-01-06 defaults to the last complete week, 2026-12-28. Both
    that window and all three priors are 2026, so nothing is `< 2026` and the
    original check returned False -- while the 2027 YTD report contains only
    Jan 1-2. Every December hour vanished.
    """
    assert needs_last_year(date(2026, 12, 28), date(2027, 1, 6)) is True
    assert needs_last_year(date(2026, 12, 28), date(2027, 1, 8)) is True


def test_needs_last_year_counts_the_current_window_not_only_the_priors():
    """A target week wholly in a previous year must be caught by the CURRENT
    window even if it had no priors to consider."""
    assert needs_last_year(date(2025, 12, 29), date(2026, 1, 5)) is True


def test_the_two_report_names_are_the_ones_recon_recorded():
    assert REPORT_YTD == "Time Ledger Review (YTD)"
    assert REPORT_LAST_YEAR == "Time Ledger Review (Last Year)"


def test_windows_outside_coverage_catches_a_week_two_years_back():
    """Fixing the reference year alone only moved the boundary one year.

    `--week 2024-11-04` run in 2026 needs 2024 data. needs_last_year returns
    True, so YTD(2026) + Last Year(2025) are fetched -- neither holds a 2024
    row. The export is non-empty so the empty-export guard stays silent, and no
    name goes unresolved so unknown_ledger_user stays silent: every member at
    H=0.00 / M=0.00 with the escalation column lit and ZERO deviations. That is
    the worst output this tool can produce.
    """
    from wtr.portal.ledger import coverage_years, windows_outside_coverage

    today = date(2026, 8, 4)
    assert coverage_years(today) == {2025, 2026}
    assert len(windows_outside_coverage(date(2024, 11, 4), today)) == 4
    # A future week is unreachable for the same reason.
    assert len(windows_outside_coverage(date(2027, 6, 7), today)) == 4


def test_windows_inside_coverage_are_not_flagged():
    """One year back and the current year are both genuinely available."""
    from wtr.portal.ledger import windows_outside_coverage

    today = date(2026, 8, 4)
    assert windows_outside_coverage(date(2025, 11, 10), today) == []
    assert windows_outside_coverage(date(2026, 7, 6), today) == []
    # January, where the four windows straddle the two available reports.
    assert windows_outside_coverage(date(2026, 1, 5), today) == []


# --- deviation scoping and aggregation -----------------------------------

def _dev(kind, subject, detail="unreadable DURATION ''"):
    from wtr.core.model import Deviation
    return Deviation(kind, subject, detail)


def test_deviations_outside_the_reported_windows_are_dropped():
    """A July report must not surface January's data problems.

    Measured on a real Jul 27 - Aug 1 run: 84 of 111 deviations were
    bad_duration and only 6 fell inside the four reported windows. 93% noise
    trains the operator to ignore the panel that stands between them and
    shipping a wrong report.
    """
    from wtr.portal.ledger import scope_deviations_to_windows

    monday = date(2026, 7, 27)
    keep = _dev("bad_duration", "quinlan 2026-07-28")
    drop = _dev("bad_duration", "quinlan 2026-01-07")
    kept = scope_deviations_to_windows([keep, drop], monday)
    assert [d.subject for d in kept] == ["quinlan 2026-07-28"]


def test_a_deviation_in_a_prior_history_window_is_kept():
    """The report covers four windows, not one. A problem three weeks back still
    moves an O/P/Q column and must stay visible."""
    from wtr.portal.ledger import scope_deviations_to_windows

    monday = date(2026, 7, 27)
    third_window_back = _dev("bad_duration", "quinlan 2026-07-08")
    assert scope_deviations_to_windows([third_window_back], monday) == [third_window_back]


def test_the_sunday_before_a_window_is_not_covered():
    """Sunday hours are excluded from the six day columns by design, so a Sunday
    date is genuinely outside the reported window."""
    from wtr.portal.ledger import scope_deviations_to_windows

    sunday = _dev("bad_duration", "quinlan 2026-07-26")      # Sun before Mon 27th
    assert scope_deviations_to_windows([sunday], date(2026, 7, 27)) == []


def test_a_deviation_with_no_parseable_date_is_always_kept():
    """bad_task_date and missing_user carry no date. Something we cannot place is
    a reason to look, never a reason to hide it."""
    from wtr.portal.ledger import scope_deviations_to_windows

    unplaceable = [_dev("bad_task_date", "quinlan row 4127", "unparseable TASK_DATE"),
                   _dev("missing_user", "row 91", "blank UserName; row skipped"),
                   _dev("empty_export", "report 84", "the export had no rows")]
    assert scope_deviations_to_windows(unplaceable, date(2026, 7, 27)) == unplaceable


def test_identical_deviations_aggregate_with_a_visible_count():
    """quinlan really had four blank entries on 2026-07-10. That is one thing to
    look at, not four lines to scroll past."""
    from wtr.portal.ledger import aggregate_deviations

    same = [_dev("bad_duration", "quinlan 2026-07-10") for _ in range(4)]
    out = aggregate_deviations(same)
    assert len(out) == 1
    assert "4" in out[0].detail


def test_aggregation_keeps_genuinely_different_deviations_apart():
    """Collapsing too eagerly would hide a second person's problem."""
    from wtr.portal.ledger import aggregate_deviations

    out = aggregate_deviations([
        _dev("bad_duration", "quinlan 2026-07-10"),
        _dev("bad_duration", "vance 2026-07-10"),
        _dev("bad_leave_range", "quinlan 2026-07-10", "to_date precedes from_date"),
    ])
    assert len(out) == 3


def test_aggregation_preserves_first_seen_order():
    """The log is read top to bottom; reordering it on every run makes diffing
    two weeks impossible."""
    from wtr.portal.ledger import aggregate_deviations

    out = aggregate_deviations([
        _dev("bad_duration", "a 2026-07-10"),
        _dev("bad_duration", "b 2026-07-10"),
        _dev("bad_duration", "a 2026-07-10"),
    ])
    assert [d.subject for d in out] == ["a 2026-07-10", "b 2026-07-10"]


def test_a_single_occurrence_gets_no_count_suffix():
    """A bare '(x1)' on every line would be noise of a different kind."""
    from wtr.portal.ledger import aggregate_deviations

    out = aggregate_deviations([_dev("bad_duration", "quinlan 2026-07-10")])
    assert "x1" not in out[0].detail and "occurrences" not in out[0].detail


def test_reported_window_dates_covers_exactly_four_mon_to_sat_weeks():
    from wtr.portal.ledger import reported_window_dates

    covered = reported_window_dates(date(2026, 7, 27))
    assert len(covered) == 24                        # 4 windows x 6 days
    assert max(covered) == date(2026, 8, 1)          # Sat of the current week
    assert min(covered) == date(2026, 7, 6)          # Mon of the third window back


# --- waiting for the Export CSV button ------------------------------------
#
# A real run died with "Locator.click: Timeout 30000ms exceeded ... locator
# resolved to <button disabled ...> ... element is not enabled". Nothing here
# touches a browser: the wait takes `sleep` and `clock` seams, so these tests
# exercise the real polling logic in microseconds.

class _Button:
    """A fake button.

    `enabled_at` is the poll on which it starts reporting enabled (None = never).
    `raises_at` are polls where `is_enabled()` raises, standing in for the element
    detaching during an Angular re-render.
    """

    def __init__(self, enabled_at=None, raises_at=()):
        self.enabled_at = enabled_at
        self.raises_at = set(raises_at)
        self.checks = 0

    def is_enabled(self, timeout=None):
        assert timeout, "the probe must carry a short timeout, not the 30s default"
        self.checks += 1
        if self.checks in self.raises_at:
            raise RuntimeError("Element is not attached to the DOM")
        return self.enabled_at is not None and self.checks >= self.enabled_at


class _Buttons:
    def __init__(self, *buttons):
        self._buttons = list(buttons)

    def count(self):
        return len(self._buttons)

    def nth(self, index):
        return self._buttons[index]


class _LateButtons(_Buttons):
    """Reports no matches at all until `appears_at`: the modal has not rendered
    its footer yet, which is not the same state as a disabled button."""

    def __init__(self, *buttons, appears_at):
        super().__init__(*buttons)
        self.appears_at = appears_at
        self.polls = 0

    def count(self):
        self.polls += 1
        return len(self._buttons) if self.polls >= self.appears_at else 0


class _Clock:
    """A clock that only advances when the code under test sleeps."""

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, ms):
        self.now += ms / 1000


def _wait(buttons, **kwargs):
    from wtr.portal.ledger import wait_for_export_button

    clock = _Clock()
    kwargs.setdefault("sleep", clock.sleep)
    kwargs.setdefault("clock", clock)
    return wait_for_export_button(buttons, **kwargs), clock


def test_an_already_enabled_button_is_returned_without_waiting():
    button = _Button(enabled_at=1)
    found, clock = _wait(_Buttons(button))
    assert found is button
    assert clock.now == 0, "a ready report must not be made to wait"


def test_a_disabled_button_is_waited_for_rather_than_clicked():
    """This is the bug: the report is still executing, so the button is rendered
    disabled, and clicking immediately burns the whole timeout inside click()."""
    button = _Button(enabled_at=4)
    found, clock = _wait(_Buttons(button), poll_ms=500)
    assert found is button
    assert clock.now == pytest.approx(1.5)          # three 500ms polls


def test_a_never_enabled_decoy_does_not_win_over_the_real_button():
    """`.first` took whichever came first in DOM order. If the page carries more
    than one Export CSV, that can be one which is never enabled."""
    decoy = _Button(enabled_at=None)
    real = _Button(enabled_at=2)
    found, _ = _wait(_Buttons(decoy, real))
    assert found is real


def test_a_button_that_never_enables_raises_an_actionable_error():
    """The old failure named a 30s click timeout, which describes the symptom and
    not the cause. This has to say what being disabled means."""
    from wtr.portal.ledger import ExportNotReady, wait_for_export_button

    clock = _Clock()
    with pytest.raises(ExportNotReady) as exc:
        wait_for_export_button(_Buttons(_Button(enabled_at=None)),
                               timeout_ms=10_000, sleep=clock.sleep, clock=clock)
    message = str(exc.value).lower()
    assert "disabled" in message
    assert "no rows" in message or "not finished" in message


def test_the_wait_gives_up_at_the_timeout_rather_than_looping_for_ever():
    from wtr.portal.ledger import wait_for_export_button

    clock = _Clock()
    with pytest.raises(RuntimeError):
        wait_for_export_button(_Buttons(_Button()), timeout_ms=10_000,
                               poll_ms=500, sleep=clock.sleep, clock=clock)
    assert clock.now == pytest.approx(10.0), "it must stop at the budget it was given"


def test_a_button_detaching_mid_check_does_not_abort_the_wait():
    """Angular re-renders the modal footer; an element resolved by count() can be
    gone by the time is_enabled() runs. That is a retry, not a failure."""
    button = _Button(enabled_at=3, raises_at=(1, 2))
    found, _ = _wait(_Buttons(button))
    assert found is button


def test_a_button_that_has_not_rendered_yet_is_waited_for_too():
    """No match at all is a different state from a disabled match, and both mean
    "not ready"."""
    button = _Button(enabled_at=1)
    found, clock = _wait(_LateButtons(button, appears_at=3), poll_ms=500)
    assert found is button
    assert clock.now > 0


def test_the_readiness_budget_clears_the_slowest_wait_measured():
    """Measured live: the wait is client-side rendering, not the server, and it ran
    69.5s / ~135s / ~165s / >180s across four observations. A budget near the top of
    that spread fails on an ordinary slow day -- 180s already did."""
    from wtr.portal.ledger import READY_TIMEOUT_MS

    assert READY_TIMEOUT_MS >= 400_000


# --- readiness lives inside _open_report, so the retry loop covers it ------

class _Anything:
    """Every attribute is itself and every call returns itself, so the whole
    Playwright chain in _open_report runs with no browser attached."""

    def __getattr__(self, name):
        return self

    def __call__(self, *args, **kwargs):
        return self


def test_open_report_waits_for_the_button_and_hands_it_back(monkeypatch):
    """Returning the button is what puts readiness inside export_report's retry
    loop. Outside it, a report that failed to execute surfaced as an unretried
    30-second click timeout."""
    from wtr.portal import ledger

    sentinel = object()
    calls = []
    monkeypatch.setattr(ledger, "wait_for_export_button",
                        lambda buttons, **kw: calls.append(kw) or sentinel)

    assert ledger._open_report(_Anything(), "https://portal", "R84") is sentinel
    assert len(calls) == 1, "readiness must be checked exactly once per open"


def test_a_readiness_failure_propagates_out_of_open_report(monkeypatch):
    """So that `except Exception` around _open_report retries it."""
    from wtr.portal import ledger

    def refuse(buttons, **kwargs):
        raise RuntimeError("still disabled")

    monkeypatch.setattr(ledger, "wait_for_export_button", refuse)
    with pytest.raises(RuntimeError, match="still disabled"):
        ledger._open_report(_Anything(), "https://portal", "R84")


def test_a_readiness_timeout_is_not_retried(monkeypatch, tmp_path):
    """The retry loop exists for a failed `Reports/84/execute`, which fails fast.
    A readiness timeout has already spent its full budget on client-side rendering,
    so retrying it would turn a ten-minute wait into thirty for the same answer."""
    from wtr.portal import ledger

    attempts = []

    def never_ready(page, base, report_name):
        attempts.append(report_name)
        raise ledger.ExportNotReady("still disabled")

    monkeypatch.setattr(ledger, "_open_report", never_ready)
    browser = _Anything()
    browser.base = "https://portal"

    with pytest.raises(ledger.ExportNotReady):
        ledger.export_report(browser, "R84", tmp_path)
    assert len(attempts) == 1, f"readiness must be attempted once, not {len(attempts)}"


def test_a_failure_to_open_the_report_is_still_retried(monkeypatch, tmp_path):
    """The 500-then-200 flakiness recon recorded must keep its retries."""
    from wtr.portal import ledger

    attempts = []

    def flaky(page, base, report_name):
        attempts.append(report_name)
        raise RuntimeError("Reports/84/execute returned 500")

    monkeypatch.setattr(ledger, "_open_report", flaky)
    monkeypatch.setattr(ledger.time, "sleep", lambda _s: None)
    browser = _Anything()
    browser.base = "https://portal"

    with pytest.raises(RuntimeError, match="after 3 attempts"):
        ledger.export_report(browser, "R84", tmp_path)
    assert len(attempts) == 3
