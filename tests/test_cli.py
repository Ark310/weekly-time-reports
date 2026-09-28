from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from openpyxl import load_workbook

from wtr.cli import output_path, parse_args, resolve_monday, run


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """`run()` calls config_store.load() and roster_store.load_roster() /
    save_roster() with no path argument, so they resolve through Path.home().
    Patching Path.home() to tmp_path means every test in this module -- not
    just the ones that remember to ask for it -- is physically unable to
    read or write the real ~/.contoso/, regardless of what a future test
    here does."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)


def test_resolve_monday_defaults_to_the_last_complete_week():
    """Run on Wed 4 Feb 2026 -> the last complete Mon-Sat week began Mon 26 Jan."""
    assert resolve_monday(None, date(2026, 2, 4)) == date(2026, 1, 26)


def test_resolve_monday_snaps_an_explicit_date_back_to_its_monday():
    assert resolve_monday("2026-01-29", date(2026, 2, 4)) == date(2026, 1, 26)


def test_resolve_monday_rejects_junk():
    with pytest.raises(SystemExit):
        resolve_monday("last-tuesday", date(2026, 2, 4))


def test_output_path_mirrors_the_existing_folder_tree(tmp_path):
    window = [date(2026, 1, d) for d in range(26, 32)]
    got = output_path(tmp_path, window)
    assert got.parent.parent.name == "January 2026"
    assert got.parent.name == "January 26 - 31"
    assert got.name == "Contoso Time Ledger 01-26 to 01-31.xlsx"


def test_parse_args_accepts_a_week_and_an_output_root():
    args = parse_args(["--week", "2026-01-26", "--output", "C:/out"])
    assert args.week == "2026-01-26"
    assert args.output == "C:/out"


def test_parse_args_show_browser_defaults_to_false_and_flips_with_the_flag():
    """--show-browser had zero coverage: nothing asserted its default, and
    nothing proved the flag actually flips it."""
    assert parse_args(["--week", "2026-01-26"]).show_browser is False
    assert parse_args(["--show-browser"]).show_browser is True


def test_run_writes_a_workbook_without_touching_a_browser(tmp_path):
    """The fetcher seam means the whole pipeline is testable offline.

    Strengthened beyond the file count and filename: this proves the
    fetched hours and the raw export records actually travelled through
    build_report/write_workbook into the sheets, not just that *some*
    workbook landed with the right name. A version of run() that dropped
    the roster or never passed rows to build_report would still have
    satisfied the original, weaker assertions.
    """
    from wtr.core.model import CalendarEntry, LeaveRecord, LedgerRow
    from wtr.portal.roster import CONTOSO, PortalUser

    monday = date(2026, 1, 26)

    def fake_fetcher(settings, mon, today):
        assert mon == monday
        rows = [LedgerRow("moretti", monday, 7.5),
                LedgerRow("slena", monday, 7.0)]
        return (
            rows, rows,
            [LeaveRecord("slena", "Half Day", monday, monday)],
            [CalendarEntry("Kashmir Day", "Holiday", date(2026, 2, 5), "Offshore")],
            [PortalUser("moretti", "Moretti Zion", CONTOSO, True),
             PortalUser("slena", "Tessa Lena", CONTOSO, True)],
            [], [{"UserName": "moretti", "DURATION": "7.5"}],
        )

    code = run(["--week", "2026-01-26", "--output", str(tmp_path)],
               fetcher=fake_fetcher, today=date(2026, 2, 4))
    assert code == 0
    written = list(tmp_path.rglob("*.xlsx"))
    assert len(written) == 1
    assert written[0].name == "Contoso Time Ledger 01-26 to 01-31.xlsx"

    workbook = load_workbook(written[0])
    assert workbook.sheetnames == ["General Report", "Flags", "export",
                                   "Validation"]

    ws = workbook["General Report"]
    by_username = {row[0].value: row for row in ws.iter_rows(min_row=3) if row[0].value}
    assert by_username["moretti"][1].value == 7.5     # column B = Monday, the fetched hours
    assert by_username["slena"][1].value == 7.0

    export = workbook["export"]
    assert [c.value for c in export[1]] == ["UserName", "DURATION"]
    assert export.cell(row=2, column=1).value == "moretti"


def test_run_carries_both_fetch_and_roster_deviations_into_the_workbook(tmp_path):
    """Nothing previously proved fetch deviations AND roster deviations both
    reach the report -- run() could forward only one of the two lists and
    every other assertion here would still pass."""
    from wtr.core.model import Deviation, LedgerRow
    from wtr.portal.roster import CONTOSO, PortalUser

    monday = date(2026, 1, 26)

    def fake_fetcher(settings, mon, today):
        rows = [LedgerRow("moretti", monday, 7.5)]
        return (
            rows, rows, [], [],
            [PortalUser("moretti", "Moretti Zion", CONTOSO, True),
             PortalUser("brand.new", "Brand New Hire", CONTOSO, True)],
            [Deviation("bad_duration", "moretti", "9999 hours looked wrong")],
            [],
        )

    code = run(["--week", "2026-01-26", "--output", str(tmp_path)],
               fetcher=fake_fetcher, today=date(2026, 2, 4))
    assert code == 0

    written = next(tmp_path.rglob("*.xlsx"))
    ws = load_workbook(written)["Validation"]
    seen = {(row[0].value, row[1].value) for row in ws.iter_rows(min_row=1)}
    assert ("bad_duration", "moretti") in seen                    # from the fetcher
    assert ("roster_department_unknown", "brand.new") in seen     # from merge_portal_users


def test_run_disables_headless_when_show_browser_is_passed(tmp_path):
    """--show-browser must reach the fetcher's settings as headless=False --
    otherwise the flag parses but does nothing."""
    from wtr.core.model import LedgerRow
    from wtr.portal.roster import CONTOSO, PortalUser

    monday = date(2026, 1, 26)
    captured = {}

    def fake_fetcher(settings, mon, today):
        captured["headless"] = settings.get("headless")
        rows = [LedgerRow("moretti", monday, 7.5)]
        return (rows, rows, [], [],
                [PortalUser("moretti", "Moretti Zion", CONTOSO, True)], [], [])

    code = run(["--week", "2026-01-26", "--output", str(tmp_path), "--show-browser"],
               fetcher=fake_fetcher, today=date(2026, 2, 4))
    assert code == 0
    assert captured["headless"] is False


def test_run_reports_a_nonzero_code_when_the_fetch_fails(tmp_path):
    def boom(settings, mon, today):
        raise RuntimeError("portal unreachable")

    code = run(["--week", "2026-01-26", "--output", str(tmp_path)],
               fetcher=boom, today=date(2026, 2, 4))
    assert code == 1
    assert list(tmp_path.rglob("*.xlsx")) == []


def test_run_reports_a_corrupt_roster_file_clearly_and_writes_nothing(tmp_path, capsys):
    """A corrupt roster must stop the run with a readable reason, not a traceback.

    The file holds hand-curated departments, exclusions and aliases, and run()
    calls save_roster unconditionally -- so continuing would overwrite it. The
    operator needs the path and the reason to act on.
    """
    from datetime import date

    from wtr.core.model import CalendarEntry, LeaveRecord, LedgerRow
    from wtr.portal.roster import CONTOSO, PortalUser

    monday = date(2026, 1, 26)

    def fetcher(settings, mon, today):
        return ([LedgerRow("moretti", monday, 7.5)], [LedgerRow("moretti", monday, 7.5)],
                [], [], [PortalUser("moretti", "Moretti Zion", CONTOSO, True)],
                [], [{"UserName": "moretti", "DURATION": "7.5"}])

    roster_file = Path.home() / ".contoso" / "wtr_roster.json"
    roster_file.parent.mkdir(parents=True, exist_ok=True)
    roster_file.write_text('{"members": [{"username": "moretti"},]}', encoding="utf-8")
    original = roster_file.read_text(encoding="utf-8")

    code = run(["--week", "2026-01-26", "--output", str(tmp_path)],
               fetcher=fetcher, today=date(2026, 2, 4))

    assert code == 1
    err = capsys.readouterr().err
    assert "Roster file unreadable" in err
    assert "wtr_roster.json" in err
    # The corrupt file must survive untouched, and no workbook written.
    assert roster_file.read_text(encoding="utf-8") == original
    assert list(tmp_path.rglob("*.xlsx")) == []


def test_run_passes_the_real_today_to_the_fetcher_not_the_target_monday(tmp_path):
    """The Critical this guards has already shipped wrong once.

    fetch_ledger decides whether to pull the Last Year report by comparing the
    needed windows against `today.year`. Passing the target Monday instead --
    `fetch_ledger(browser, monday, tmp, monday)`, a one-token slip and exactly
    the confusion behind the original bug -- restores the all-zero report, and
    no other test in the suite would notice: every fake takes `today`
    positionally and none checks its value.
    """
    from datetime import date

    from wtr.core.model import LedgerRow
    from wtr.portal.roster import CONTOSO, PortalUser

    monday = date(2026, 1, 26)
    run_today = date(2026, 2, 4)
    seen = {}

    def fetcher(settings, mon, today):
        seen["mon"] = mon
        seen["today"] = today
        rows = [LedgerRow("moretti", monday, 7.5)]
        return (rows, rows, [], [],
                [PortalUser("moretti", "Moretti Zion", CONTOSO, True)],
                [], [{"UserName": "moretti", "DURATION": "7.5"}])

    assert run(["--week", "2026-01-26", "--output", str(tmp_path)],
               fetcher=fetcher, today=run_today) == 0
    assert seen["mon"] == monday
    assert seen["today"] == run_today
    assert seen["today"] != seen["mon"], "today must not be the target Monday"


def test_default_run_passes_the_actual_current_date_as_today(tmp_path, monkeypatch):
    """With no --week, `today` must still be the real run date, not derived
    from the resolved Monday."""
    from datetime import date

    from wtr.core.model import LedgerRow
    from wtr.portal.roster import CONTOSO, PortalUser

    seen = {}

    def fetcher(settings, mon, today):
        seen["mon"], seen["today"] = mon, today
        rows = [LedgerRow("moretti", mon, 7.5)]
        return (rows, rows, [], [],
                [PortalUser("moretti", "Moretti Zion", CONTOSO, True)],
                [], [{"UserName": "moretti", "DURATION": "7.5"}])

    run(["--output", str(tmp_path)], fetcher=fetcher, today=date(2027, 1, 6))
    assert seen["today"] == date(2027, 1, 6)
    assert seen["mon"] == date(2026, 12, 28)      # last complete week


# --- --pdf and --headless-email -------------------------------------------

def _fetcher_for(monday):
    from datetime import timedelta

    from wtr.core.model import LedgerRow
    from wtr.portal.roster import CONTOSO, PortalUser

    def fetcher(settings, mon, today):
        rows = [LedgerRow("moretti", monday + timedelta(days=d), 7.5, billable=True)
                for d in range(6)]
        return (rows, rows, [], [],
                [PortalUser("moretti", "Moretti Zion", CONTOSO, True)],
                [], [{"UserName": "moretti", "DURATION": "7.5"}])
    return fetcher


def test_the_pdf_flag_writes_a_pdf_beside_the_workbook(tmp_path):
    from datetime import date

    monday = date(2026, 1, 26)
    code = run(["--week", "2026-01-26", "--output", str(tmp_path), "--pdf"],
               fetcher=_fetcher_for(monday), today=date(2026, 2, 4))
    assert code == 0
    assert len(list(tmp_path.rglob("*.xlsx"))) == 1
    pdfs = list(tmp_path.rglob("*.pdf"))
    assert len(pdfs) == 1
    assert pdfs[0].read_bytes()[:5] == b"%PDF-"
    assert pdfs[0].stem == list(tmp_path.rglob("*.xlsx"))[0].stem


def test_no_pdf_is_written_without_the_flag(tmp_path):
    from datetime import date

    run(["--week", "2026-01-26", "--output", str(tmp_path)],
        fetcher=_fetcher_for(date(2026, 1, 26)), today=date(2026, 2, 4))
    assert list(tmp_path.rglob("*.pdf")) == []


def test_headless_email_refuses_when_no_recipients_are_configured(tmp_path, capsys):
    """A scheduled run that silently sends to nobody would look like success while
    the report never arrives. The exit code is the only signal the task gives."""
    from datetime import date

    code = run(["--week", "2026-01-26", "--output", str(tmp_path),
                "--headless-email"],
               fetcher=_fetcher_for(date(2026, 1, 26)), today=date(2026, 2, 4))
    assert code == 1
    assert "recipient" in capsys.readouterr().err.lower()
    # Both outputs are still produced -- the send failing must not lose the work.
    assert len(list(tmp_path.rglob("*.xlsx"))) == 1
    assert len(list(tmp_path.rglob("*.pdf"))) == 1


def test_headless_email_sends_both_attachments_to_the_configured_recipients(tmp_path):
    """The whole unattended path, with the dispatcher stubbed -- no mail is sent."""
    from datetime import date

    from wtr.store import config as config_store

    config_store.save({"username": "AbdulK",
                       "email_recipients": ["user@contoso.example"]})

    sent: list = []
    import wtr.notify.outlook as outlook_mod
    real_send = outlook_mod.send_report

    def recording_send(**kw):
        sent.append(kw)
        return real_send(**kw, dispatcher=lambda message: None)

    import wtr.cli as cli_mod
    original = cli_mod._email_report

    def patched(cfg, report, workbook_path, pdf_path, **kw):
        outlook_mod.send_report = recording_send
        try:
            return original(cfg, report, workbook_path, pdf_path, **kw)
        finally:
            outlook_mod.send_report = real_send

    cli_mod._email_report = patched
    try:
        code = run(["--week", "2026-01-26", "--output", str(tmp_path),
                    "--headless-email"],
                   fetcher=_fetcher_for(date(2026, 1, 26)), today=date(2026, 2, 4))
    finally:
        cli_mod._email_report = original

    assert code == 0
    assert sent, "send_report should have been called"
    assert sent[0]["to"] == ["user@contoso.example"]
    assert sorted(Path(p).suffix for p in sent[0]["attachments"]) == [".pdf", ".xlsx"]


# --- --to, for a test send that leaves the settings alone ------------------

def _recording_send(sent: list):
    """Patch outlook.send_report so nothing is sent, following this module's
    existing pattern. Returns (install, restore)."""
    import wtr.notify.outlook as outlook_mod

    real_send = outlook_mod.send_report

    def recording(**kw):
        sent.append(kw)
        return real_send(**kw, dispatcher=lambda message: None)

    return outlook_mod, real_send, recording


def _run_email(argv, tmp_path, sent):
    from datetime import date

    outlook_mod, real_send, recording = _recording_send(sent)
    outlook_mod.send_report = recording
    try:
        return run([*argv, "--output", str(tmp_path), "--headless-email"],
                   fetcher=_fetcher_for(date(2026, 1, 26)), today=date(2026, 2, 4))
    finally:
        outlook_mod.send_report = real_send


def test_to_overrides_the_configured_recipients_and_leaves_them_saved(tmp_path):
    """A test send has to reach one address without also mailing the real list, and
    without editing email_recipients -- a run that died half way would otherwise
    leave the saved settings pointing at whoever was testing."""
    from wtr.store import config as config_store

    config_store.save({"username": "AbdulK",
                       "email_recipients": ["user@contoso.example", "user@contoso.example"]})
    sent: list = []

    code = _run_email(["--week", "2026-01-26", "--to", "user@contoso.example"],
                      tmp_path, sent)

    assert code == 0
    assert sent[0]["to"] == ["user@contoso.example"], "it must not mail the real list"
    assert config_store.load()["email_recipients"] == ["user@contoso.example",
                                                       "user@contoso.example"]


def test_without_to_the_configured_recipients_are_still_used(tmp_path):
    from wtr.store import config as config_store

    config_store.save({"username": "AbdulK",
                       "email_recipients": ["user@contoso.example"]})
    sent: list = []

    assert _run_email(["--week", "2026-01-26"], tmp_path, sent) == 0
    assert sent[0]["to"] == ["user@contoso.example"]


def test_to_is_enough_when_nothing_is_configured(tmp_path):
    """So a fresh machine can test-send before any recipient has been saved."""
    from wtr.store import config as config_store

    config_store.save({"username": "AbdulK"})
    sent: list = []

    assert _run_email(["--week", "2026-01-26", "--to", "user@contoso.example"],
                      tmp_path, sent) == 0
    assert sent[0]["to"] == ["user@contoso.example"]


def test_the_parser_accepts_repeated_to_flags():
    args = parse_args(["--headless-email", "--to", "a@x.com", "--to", "b@x.com"])
    assert args.to == ["a@x.com", "b@x.com"]
    assert parse_args(["--headless-email"]).to is None


# ------------------------------------- the two-factor provider reaches the portal
#
# Both real fetchers open their own browser and sign in, so a run asks for two
# codes. If either forgets to forward the provider, the prompt never appears and
# the run dies on "there is no way to supply one" -- with the app sitting right
# there, able to ask. Neither fetcher had any test before this.


class _FakeBrowserCtx:
    def __init__(self, *args, **kwargs):
        self.base = "https://example.test"
        self.timeout_ms = 30_000

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _stub_portal(monkeypatch, seen):
    """Replace every portal call the default fetchers make. No browser starts."""
    import wtr.portal.browser as browser_mod
    import wtr.portal.holidays as holidays_mod
    import wtr.portal.ledger as ledger_mod
    import wtr.portal.leaves as leaves_mod
    import wtr.portal.login as login_mod
    import wtr.portal.roster as roster_mod
    import wtr.portal.tickets as tickets_mod
    import wtr.store.creds as creds_mod

    monkeypatch.setattr(browser_mod, "PortalBrowser", _FakeBrowserCtx)
    monkeypatch.setattr(creds_mod, "load_password", lambda user: "s3cret")

    def fake_login(browser, username, password, code_provider=None):
        seen.append(code_provider)

    monkeypatch.setattr(login_mod, "login", fake_login)
    monkeypatch.setattr(ledger_mod, "fetch_ledger",
                        lambda b, m, d, t: ([], [], []))
    monkeypatch.setattr(leaves_mod, "fetch_leaves", lambda b: ([], []))
    monkeypatch.setattr(holidays_mod, "fetch_holidays", lambda b: ([], []))
    monkeypatch.setattr(roster_mod, "fetch_users", lambda b: ([], []))
    monkeypatch.setattr(tickets_mod, "fetch_ticket_facts", lambda b, d: ({}, []))


def test_the_ledger_fetcher_hands_the_portal_a_way_to_ask_for_a_code(monkeypatch):
    from datetime import date

    from wtr.cli import _default_fetcher

    seen = []
    _stub_portal(monkeypatch, seen)
    provider = lambda attempt, reason="": "123456"   # noqa: E731

    _default_fetcher({"username": "AbdulK", "portal_url": "https://example.test"},
                     date(2026, 8, 31), date(2026, 9, 9), code_provider=provider)
    assert seen == [provider]


def test_the_tickets_fetcher_hands_the_portal_a_way_to_ask_for_a_code(monkeypatch):
    from wtr.cli import _default_ticket_fetcher

    seen = []
    _stub_portal(monkeypatch, seen)
    provider = lambda attempt, reason="": "123456"   # noqa: E731

    _default_ticket_fetcher({"username": "AbdulK",
                             "portal_url": "https://example.test"},
                            code_provider=provider)
    assert seen == [provider]


def test_an_unattended_run_passes_no_provider_and_so_fails_loudly(monkeypatch):
    """The weekly --headless-email task. Nothing can answer a prompt there, so
    the fetcher must hand the portal None and let login() say what to do rather
    than hang waiting for a dialog nobody will ever see."""
    from datetime import date

    from wtr.cli import _default_fetcher

    seen = []
    _stub_portal(monkeypatch, seen)
    _default_fetcher({"username": "AbdulK", "portal_url": "https://example.test"},
                     date(2026, 8, 31), date(2026, 9, 9))
    assert seen == [None]
