"""wtr/gui/worker.py: run_pipeline (plain function) and PortalWorker (QObject).

run_pipeline is exercised with no `qapp` fixture at all in most of this file
-- that absence is itself part of the proof that the pipeline needs no Qt and
no display. Only the PortalWorker tests request `qapp`.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from wtr.core.model import RosterEntry
from wtr.gui.worker import PortalWorker, RunRequest, RunResult, run_pipeline
from wtr.report.excel_writer import WorkbookLocked

MONDAY = date(2026, 1, 26)
TODAY = date(2026, 2, 4)


def _request(tmp_path, *, username="tester"):
    roster = [RosterEntry(username=username, display_name=username,
                         department="SQA", included=True)]
    settings = {
        "portal_url": "https://portal.contoso.example",
        "username": username,
        # A real config dict never has a "password" key -- config.load()/
        # save() strip anything secret-shaped on the way in and out. It is
        # planted here anyway so test_progress_labels_never_contain_a_credential
        # below proves run_pipeline's labels are built from fixed step names
        # rather than ever formatting the settings dict itself, which is the
        # only path a stray secret could take into a progress message.
        "password": "s3cret",
        "headless": True,
        "regular_days_baseline": 4.86,
        "standard_hours": 7.0,
        "half_day_weight": 0.5,
        "red_threshold": 7.0,
        "holiday_locations": ["Offshore", "Karachi"],
    }
    return RunRequest(
        monday=MONDAY, today=TODAY, settings=settings, roster=roster,
        selected={username}, output_root=tmp_path,
    )


def _fake_fetcher(settings, monday, today):
    """The 7-tuple shape wtr.cli._default_fetcher returns: rows, prior_rows,
    leaves, calendar_entries, users, deviations, records."""
    return [], [], [], [], [], [], []


def _boom_fetcher(settings, monday, today):
    # Deliberately does NOT say "portal" -- see
    # test_a_fetch_failure_surfaces_the_step_name_not_a_bare_exception.
    raise RuntimeError("connection refused")


# --------------------------------------------------------- run_pipeline: happy path

def test_run_pipeline_produces_a_report_and_path_without_qt_or_a_browser(tmp_path):
    result = run_pipeline(_request(tmp_path), fetcher=_fake_fetcher, progress=None)
    assert result.output_path.suffix == ".xlsx"
    assert [m.username for m in result.report.members]


def test_run_pipeline_forwards_progress_labels_in_order(tmp_path):
    """The plan's own draft asserted `seen == sorted(seen, key=lambda _: 0)`.
    That is a no-op: sorted() with a constant key always returns the input
    unchanged, so the assertion compares `seen` to itself and cannot fail
    regardless of what run_pipeline does. Replaced with two real
    constraints: the portal fetch is announced strictly before the workbook
    write (not merely "both appear somewhere"), and the numeric step count
    never goes backward and actually advances from start to finish.
    """
    seen = []
    run_pipeline(_request(tmp_path), fetcher=_fake_fetcher,
                 progress=lambda l, d, t: seen.append((l, d, t)))
    labels = [label for label, _, _ in seen]
    assert any("portal" in l.lower() for l in labels)
    assert any("workbook" in l.lower() or "report" in l.lower() for l in labels)

    portal_index = next(i for i, l in enumerate(labels) if "portal" in l.lower())
    report_index = next(i for i, l in enumerate(labels)
                        if "workbook" in l.lower() or "report" in l.lower())
    assert portal_index < report_index

    steps = [done for _, done, _ in seen]
    assert steps == sorted(steps)          # never regresses
    assert steps[-1] > steps[0]             # and it actually moves


def test_progress_labels_never_contain_a_credential(tmp_path):
    """The log is copy/saveable per spec §7, so a leak here would be pasted
    into a ticket. _request() plants a "password" key in the settings dict
    (a real config dict never has one) precisely so this test bites: if
    run_pipeline ever built a label by formatting the settings dict instead
    of using a fixed step name, "s3cret" would appear here.
    """
    seen = []
    run_pipeline(_request(tmp_path, username="AbdulK"), fetcher=_fake_fetcher,
                 progress=lambda l, d, t: seen.append(l))
    joined = " ".join(seen)
    assert "s3cret" not in joined and "password" not in joined.lower()


# ----------------------------------------------------------- run_pipeline: failure

def test_a_fetch_failure_surfaces_the_step_name_not_a_bare_exception(tmp_path):
    """_boom_fetcher's own message ("connection refused") deliberately does
    not mention "portal" -- if it did, this test would pass whether or not
    run_pipeline added any context of its own, exactly the no-op risk this
    file's docstrings warn about elsewhere."""
    with pytest.raises(RuntimeError, match="portal"):
        run_pipeline(_request(tmp_path), fetcher=_boom_fetcher, progress=None)


def test_a_fetch_failure_preserves_the_original_exception_type(tmp_path):
    """Wrapping must add context without flattening the type -- the same
    mechanism has to keep WorkbookLocked as WorkbookLocked later in the
    pipeline (see test_workbook_locked_survives_run_pipeline_as_itself), and
    this proves it is not RuntimeError-specific."""
    def boom(settings, monday, today):
        raise ValueError("dns lookup failed")

    with pytest.raises(ValueError, match="portal"):
        run_pipeline(_request(tmp_path), fetcher=boom, progress=None)


def test_workbook_locked_survives_run_pipeline_as_itself(tmp_path, monkeypatch):
    """The one exception a caller must be able to catch by type, not by
    string-matching a message: Task 10 shows a specific "close it in Excel
    and retry" action for WorkbookLocked and a generic error dialog for
    everything else. run_pipeline must not flatten it into a bare string or
    a different exception type on its way out.
    """
    import wtr.gui.worker as worker

    def locked_write(report, path, *, raw_records=None, **kw):
        raise WorkbookLocked("close it in Excel and retry")

    monkeypatch.setattr(worker, "write_workbook", locked_write)
    with pytest.raises(WorkbookLocked, match="close it in Excel"):
        run_pipeline(_request(tmp_path), fetcher=_fake_fetcher, progress=None)


# --------------------------------------------------------------- PortalWorker

def test_the_worker_emits_failed_rather_than_raising_into_the_event_loop(qapp):
    """An exception escaping a QThread slot terminates the thread and the UI
    is left showing a spinner forever. It must become a failed(str) signal."""
    worker = PortalWorker(_request(Path(".")), fetcher=_boom_fetcher)
    failures = []
    worker.failed.connect(failures.append)
    worker.run()
    assert failures and "portal" in failures[0].lower()


def test_the_worker_forwards_progress_and_finished_without_logic_of_its_own(
    qapp, tmp_path,
):
    """PortalWorker's whole job is turning run_pipeline's callback and return
    value into signals -- proving both arrive intact is what tells apart a
    thin wrapper from one that has grown pipeline logic of its own."""
    worker = PortalWorker(_request(tmp_path), fetcher=_fake_fetcher)
    seen_labels = []
    results = []
    worker.progress.connect(lambda label, done, total: seen_labels.append(label))
    worker.finished.connect(results.append)
    worker.run()

    assert any("portal" in l.lower() for l in seen_labels)
    assert len(results) == 1 and isinstance(results[0], RunResult)


def test_the_worker_preserves_the_workbook_locked_message_not_a_generic_string(
    qapp, tmp_path, monkeypatch,
):
    """The Qt signal boundary can only carry a str either way -- but that str
    must be WorkbookLocked's own actionable message, not a flattened generic
    failure, or Task 10 has nothing useful to show the user."""
    import wtr.gui.worker as worker

    def locked_write(report, path, *, raw_records=None, **kw):
        raise WorkbookLocked("close it in Excel and retry")

    monkeypatch.setattr(worker, "write_workbook", locked_write)
    w = PortalWorker(_request(tmp_path), fetcher=_fake_fetcher)
    failures = []
    w.failed.connect(failures.append)
    w.run()
    assert failures and "close it in excel" in failures[0].lower()


# --- the billable review, carried through the pipeline --------------------

def _flagging_tickets(settings):
    """A fake ticket fetcher: one closed internal ticket."""
    from wtr.core.billable_review import TicketFacts

    return {"47845": TicketFacts("47845", organization="Contoso ",
                                 status="Closed", days_since_update=400)}, []


def test_no_ticket_fetcher_means_no_review_and_no_portal_contact(tmp_path):
    """This is the guard that matters. Every pipeline test injects a fake fetcher;
    defaulting to the real tickets fetch here would have all of them open a browser
    and log in behind the test's back."""
    result = run_pipeline(_request(tmp_path), fetcher=_fake_fetcher)
    assert result.billable_flags == ()
    assert result.billable_note == ""

    from openpyxl import load_workbook
    assert "Billable Review" not in load_workbook(result.output_path).sheetnames


def test_an_injected_ticket_fetcher_produces_flags_and_a_sheet(tmp_path):
    from openpyxl import load_workbook

    result = run_pipeline(_request(tmp_path), fetcher=_fake_fetcher,
                          ticket_fetcher=_flagging_tickets)
    assert "Billable Review" in load_workbook(result.output_path).sheetnames
    assert isinstance(result.billable_flags, tuple), "must cross the thread boundary"


def test_a_tickets_report_failure_does_not_lose_the_run(tmp_path):
    """The weekly numbers do not depend on the tickets report. Losing a whole run
    because a second export was slow would be the wrong trade."""
    def broken(settings):
        raise RuntimeError("the tickets report timed out")

    result = run_pipeline(_request(tmp_path), fetcher=_fake_fetcher,
                          ticket_fetcher=broken)
    assert result.report is not None
    assert result.output_path.exists()
    assert "timed out" in result.billable_note


def test_no_ticket_facts_says_which_checks_were_skipped(tmp_path):
    """"Nothing flagged" must never be confused with "we could not look"."""
    result = run_pipeline(_request(tmp_path), fetcher=_fake_fetcher,
                          ticket_fetcher=lambda settings: ({}, []))
    assert "skipped" in result.billable_note.lower()


def test_a_tickets_report_deviation_reaches_the_report(tmp_path):
    """So an unavailable report is visible on the Validation sheet too."""
    from wtr.core.model import Deviation

    def unavailable(settings):
        return {}, [Deviation("tickets_report_unavailable", "All Tickets Report",
                              "could not be exported")]

    result = run_pipeline(_request(tmp_path), fetcher=_fake_fetcher,
                          ticket_fetcher=unavailable)
    assert any(d.kind == "tickets_report_unavailable"
               for d in result.report.deviations)


# ------------------------------------------------- asking for a two-factor code
#
# The portal's code expires in 30 seconds, so it has to be asked for at the
# moment the portal wants it -- mid-run, from the worker thread -- and Qt forbids
# touching a dialog from anywhere but the UI thread. The worker therefore emits a
# signal and waits; the UI thread shows the prompt and hands the answer back.


def test_the_worker_asks_for_a_code_and_waits_for_the_answer(qapp):
    worker = PortalWorker.__new__(PortalWorker)
    PortalWorker.__init__(worker, _request_stub())

    worker.needs_code.connect(lambda attempt, reason: worker.supply_code("123456"))
    assert worker._ask_for_code(1, "") == "123456"


def test_the_prompt_carries_the_attempt_and_why_the_last_code_was_refused(qapp):
    worker = PortalWorker.__new__(PortalWorker)
    PortalWorker.__init__(worker, _request_stub())

    seen = []
    worker.needs_code.connect(
        lambda attempt, reason: (seen.append((attempt, reason)),
                                 worker.supply_code("000000")))
    worker._ask_for_code(2, "That code has expired")
    assert seen == [(2, "That code has expired")]


def test_an_unanswered_prompt_does_not_park_the_worker_for_ever(qapp, monkeypatch):
    """Nothing is connected, so no answer can arrive. Without a bounded wait the
    thread would sit here for ever and the app could not close cleanly."""
    import wtr.gui.worker as worker_mod

    monkeypatch.setattr(worker_mod, "CODE_WAIT_TIMEOUT_S", 0.05)
    worker = PortalWorker.__new__(PortalWorker)
    PortalWorker.__init__(worker, _request_stub())

    assert worker._ask_for_code(1, "") is None


def test_a_cancelled_prompt_comes_back_as_no_code(qapp):
    worker = PortalWorker.__new__(PortalWorker)
    PortalWorker.__init__(worker, _request_stub())

    worker.needs_code.connect(lambda attempt, reason: worker.supply_code(None))
    assert worker._ask_for_code(1, "") is None


def test_the_real_fetchers_are_given_a_way_to_ask_for_a_code(qapp, monkeypatch):
    """The wiring that makes the prompt appear at all. Both real fetchers open
    their own browser and sign in, so both need the provider."""
    import wtr.cli as cli_mod
    import wtr.gui.worker as worker_mod

    seen = {}

    def fake_fetcher(settings, monday, today, *, code_provider=None):
        seen["ledger"] = code_provider
        return ([], [], [], [], [], [], [])

    def fake_ticket_fetcher(settings, *, code_provider=None):
        seen["tickets"] = code_provider
        return {}, []

    monkeypatch.setattr(worker_mod, "_default_fetcher", fake_fetcher)
    monkeypatch.setattr(cli_mod, "_default_ticket_fetcher", fake_ticket_fetcher)

    worker = PortalWorker.__new__(PortalWorker)
    PortalWorker.__init__(worker, _request_stub())

    worker._fetcher({}, MONDAY, TODAY)
    worker._ticket_fetcher({})
    assert seen["ledger"] == worker._ask_for_code
    assert seen["tickets"] == worker._ask_for_code


def test_an_injected_fetcher_is_left_exactly_as_it_was(qapp):
    """The seam every test in this suite relies on. A 3-argument fake must not
    be wrapped, re-signed, or handed a provider it never asked for."""
    def fake(settings, monday, today):
        return ([], [], [], [], [], [], [])

    worker = PortalWorker.__new__(PortalWorker)
    PortalWorker.__init__(worker, _request_stub(), fetcher=fake)
    assert worker._fetcher is fake


def _request_stub():
    from pathlib import Path as _P
    return RunRequest(monday=MONDAY, today=TODAY, settings={}, roster=[],
                      selected=set(), output_root=_P("."))
