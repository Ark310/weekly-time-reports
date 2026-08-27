"""The holiday backfill: one page, read-only, additive, and safe to re-run."""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import backfill_holidays as backfill
from wtr.core.model import CalendarEntry, Deviation
from wtr.store import holidays as holiday_store


def entry(name, day, location="Offshore", entry_type="Holiday"):
    return CalendarEntry(name=name, entry_type=entry_type, day=day, location=location)


SCRAPED = [
    entry("Kashmir Day", date(2026, 2, 5)),
    entry("Simcoe Day", date(2026, 8, 3), "Onshore"),
    entry("Recovered Saturday", date(2026, 8, 8), "Karachi", "Working Day"),
]


@pytest.fixture
def portal(monkeypatch, tmp_path):
    """Stand in for the browser, the login and the keyring.

    No test in this suite may reach the real portal, and none may reach the real
    `~/.contoso` — `holidays_path` is redirected here as well as by conftest's
    home isolation, belt and braces, because this script's whole purpose is to
    write to that file.
    """
    visited: list[str] = []

    class FakeBrowser:
        def __init__(self, base, headless=True, **kw):
            self.base = base
            self.headless = headless
            visited.append(f"browser(headless={headless})")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(backfill, "PortalBrowser", FakeBrowser)
    monkeypatch.setattr(backfill, "login",
                        lambda browser, user, pw: visited.append(f"login({user})"))
    monkeypatch.setattr(backfill, "load_password", lambda user: "not-a-real-password")
    monkeypatch.setattr(backfill, "fetch_holidays",
                        lambda browser: (visited.append("holidays"), (list(SCRAPED), []))[1])
    monkeypatch.setattr(backfill.config_store, "load",
                        lambda: {"portal_url": "https://example.invalid",
                                 "username": "AbdulK",
                                 "holiday_locations": ["Karachi", "Offshore"]})
    store_file = tmp_path / "wtr_holidays.json"
    monkeypatch.setattr(holiday_store, "holidays_path", lambda: store_file)
    return visited, store_file


def test_it_reads_the_calendar_and_records_the_holidays(portal, capsys):
    visited, store_file = portal
    assert backfill.main(["--headless"]) == 0

    recorded = holiday_store.load(store_file)
    assert [e.name for e in recorded] == ["Kashmir Day", "Simcoe Day"]
    out = capsys.readouterr().out
    assert "2 holiday(s)" in out and "+2 new" in out


def test_a_working_day_is_read_but_not_filed_as_a_holiday(portal):
    """"Working Day" is the portal's opposite signal — a Saturday that counts.

    Filing one in a list of public holidays states the inverse of what it means.
    """
    _visited, store_file = portal
    backfill.main(["--headless"])
    assert "Recovered Saturday" not in [e.name for e in holiday_store.load(store_file)]


def test_only_the_holidays_page_is_opened(portal):
    """The session is deliberately narrow: log in, read one page, stop.

    The operator's standing rule is that the portal is read-only and nothing
    navigates unguided, so a second page appearing here should fail the test rather
    than be discovered in a browser window.
    """
    visited, _ = portal
    backfill.main(["--headless"])
    assert visited == ["browser(headless=True)", "login(AbdulK)", "holidays"]


def test_the_browser_is_visible_unless_headless_is_asked_for(portal):
    """Guided means watchable. The default has to be the visible one."""
    visited, _ = portal
    backfill.main([])
    assert "browser(headless=False)" in visited


def test_a_dry_run_writes_nothing(portal):
    _visited, store_file = portal
    assert backfill.main(["--headless", "--dry-run"]) == 0
    assert not store_file.exists()


def test_running_it_twice_changes_nothing_the_second_time(portal):
    """Additive by construction, so a re-run after a portal update is safe."""
    _visited, store_file = portal
    backfill.main(["--headless"])
    first = store_file.read_bytes()
    backfill.main(["--headless"])
    assert store_file.read_bytes() == first


def test_it_does_not_delete_history_the_portal_no_longer_shows(portal, monkeypatch):
    """The reason the history exists at all.

    A holiday that has dropped off the portal still explains a Regular Days figure
    on a report somebody may still be reading.
    """
    _visited, store_file = portal
    backfill.main(["--headless"])
    monkeypatch.setattr(backfill, "fetch_holidays",
                        lambda browser: ([entry("Kashmir Day", date(2026, 2, 5))], []))
    backfill.main(["--headless"])
    assert "Simcoe Day" in [e.name for e in holiday_store.load(store_file)]


def test_a_location_outside_the_configured_set_is_reported_not_hidden(portal, capsys):
    """Simcoe Day is Onshore-only and was never deducted from Regular Days.

    It is recorded either way, and the run says so — a location that is stored but
    never applied is worth seeing at the moment it is stored.
    """
    backfill.main(["--headless"])
    out = capsys.readouterr().out
    assert "Onshore" in out
    assert "NOT applied" in out


def test_an_unrecognised_calendar_type_is_named_rather_than_dropped(portal, monkeypatch,
                                                                    capsys):
    """The portal's Type column is free text. A type we do not know is not filed,
    and saying nothing about it is how a calendar rule goes missing."""
    monkeypatch.setattr(backfill, "fetch_holidays", lambda browser: (
        [CalendarEntry("Half Day Friday", "Short Day", date(2026, 7, 3), "Offshore")], []))
    backfill.main(["--headless"])
    out = capsys.readouterr().out
    assert "unrecognised type" in out
    assert "Half Day Friday" in out


def test_a_bad_row_reported_by_the_scraper_is_surfaced(portal, monkeypatch, capsys):
    monkeypatch.setattr(backfill, "fetch_holidays", lambda browser: (
        [], [Deviation("bad_calendar_date", "calendar 7 'Eid'",
                       "unparseable date; row skipped")]))
    backfill.main(["--headless"])
    assert "bad_calendar_date" in capsys.readouterr().out


def test_it_refuses_without_a_configured_username(portal, monkeypatch, capsys):
    monkeypatch.setattr(backfill.config_store, "load", lambda: {"username": ""})
    assert backfill.main(["--headless"]) == 2
    assert "No portal username" in capsys.readouterr().out
