"""The roster audit: one page, read-only, and it writes nothing at all."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import audit_roster
from wtr.core.model import RosterEntry
from wtr.portal.roster import PortalUser


def member(username, department="SQA", included=True, display_name=None):
    return RosterEntry(username, display_name or username, department, (), included)


def portal_user(username, display_name=None, active=True):
    # `is None`, not `or`: an explicit "" is the blank-cell case under test, and
    # collapsing it back to the username made that test pass against nothing.
    name = username if display_name is None else display_name
    return PortalUser(username, name, "Contoso", active)


# --- the comparison itself -------------------------------------------------

def test_a_portal_user_missing_from_the_roster_is_reported_as_a_joiner():
    result = audit_roster.audit([member("oakes")],
                                [portal_user("oakes"), portal_user("newjoiner")])
    assert len(result["joiners"]) == 1
    assert "newjoiner" in result["joiners"][0]


def test_a_roster_member_missing_from_the_portal_is_reported():
    result = audit_roster.audit([member("oakes"), member("gone", included=False)],
                                [portal_user("oakes")])
    assert len(result["leavers"]) == 1
    assert "gone" in result["leavers"][0]


def test_a_deactivated_user_who_is_still_selected_is_the_headline_finding():
    """The gap the tool was blind to.

    `merge_portal_users` reconciles on username alone and never reads `active`, so
    somebody who has left and been deactivated stays selected and keeps appearing
    in the report with zero hours -- reading as a person who logged nothing rather
    than a person who is gone.
    """
    result = audit_roster.audit([member("leaver", included=True)],
                                [portal_user("leaver", active=False)])
    assert len(result["inactive_but_selected"]) == 1
    assert "leaver" in result["inactive_but_selected"][0]
    assert result["inactive_already_excluded"] == []


def test_a_deactivated_user_already_excluded_is_separated_from_the_headline():
    """Nothing to do about them, so they must not dilute the list that needs action."""
    result = audit_roster.audit([member("leaver", included=False)],
                                [portal_user("leaver", active=False)])
    assert result["inactive_but_selected"] == []
    assert len(result["inactive_already_excluded"]) == 1


def test_an_active_selected_user_raises_nothing():
    result = audit_roster.audit([member("oakes")], [portal_user("oakes")])
    assert all(not rows for rows in result.values())


def test_a_changed_display_name_is_reported():
    result = audit_roster.audit([member("oakes", display_name="oakes")],
                                [portal_user("oakes", "Oakes Sandoval")])
    assert len(result["renamed"]) == 1
    assert "Oakes Sandoval" in result["renamed"][0]


def test_a_blank_portal_display_name_is_not_reported_as_a_rename():
    """A blank cell is missing data, not a new name. Treating it as a change would
    propose overwriting a real name with nothing."""
    result = audit_roster.audit([member("oakes", display_name="Oakes Sandoval")],
                                [portal_user("oakes", "")])
    assert result["renamed"] == []


def test_matching_display_names_are_not_reported():
    result = audit_roster.audit([member("oakes", display_name="Oakes Sandoval")],
                                [portal_user("oakes", "Oakes Sandoval")])
    assert result["renamed"] == []


# --- the session ------------------------------------------------------------

@pytest.fixture
def portal(monkeypatch):
    visited: list[str] = []

    class FakeBrowser:
        def __init__(self, base, headless=True, **kw):
            visited.append(f"browser(headless={headless})")

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(audit_roster, "PortalBrowser", FakeBrowser)
    monkeypatch.setattr(audit_roster, "login",
                        lambda b, u, p: visited.append(f"login({u})"))
    monkeypatch.setattr(audit_roster, "load_password", lambda u: "not-a-real-password")
    monkeypatch.setattr(audit_roster, "fetch_users", lambda b: (
        visited.append("users"), ([portal_user("oakes"),
                                   portal_user("leaver", active=False)], []))[1])
    monkeypatch.setattr(audit_roster.config_store, "load",
                        lambda: {"portal_url": "https://example.invalid",
                                 "username": "AbdulK"})
    monkeypatch.setattr(audit_roster.roster_store, "load_roster",
                        lambda: [member("oakes"), member("leaver", included=True)])
    return visited


def test_only_the_users_page_is_opened(portal):
    """Log in, read one page, stop.

    The row actions on that table are Edit User and Delete User. A second page
    turning up here should fail the suite rather than be noticed in a browser.
    """
    assert audit_roster.main(["--headless"]) == 0
    assert portal == ["browser(headless=True)", "login(AbdulK)", "users"]


def test_the_browser_is_visible_unless_headless_is_asked_for(portal):
    audit_roster.main([])
    assert "browser(headless=False)" in portal


def test_it_writes_nothing(portal, monkeypatch):
    """The roster is hand-curated and has been lost twice. This script reads.

    Asserted by making any save explode: if the audit ever grows a write, this
    fails rather than the operator discovering it afterwards.
    """
    def explode(*args, **kwargs):
        raise AssertionError("the audit must never write the roster")

    monkeypatch.setattr(audit_roster.roster_store, "save_roster", explode)
    assert audit_roster.main(["--headless"]) == 0


def test_an_empty_portal_list_is_called_a_failed_read(portal, monkeypatch, capsys):
    """An empty read is a fetch failure, not everybody leaving the company.

    Printing 80 members as leavers would bury that under a page of noise pointing
    the wrong way.
    """
    monkeypatch.setattr(audit_roster, "fetch_users", lambda b: ([], []))
    assert audit_roster.main(["--headless"]) == 1
    out = capsys.readouterr().out
    assert "EMPTY" in out and "failed read" in out
    assert "On the roster, not on the portal" not in out


def test_the_department_limitation_is_stated_not_glossed_over(portal, capsys):
    """/admin/users has no Department column. Saying nothing would let a reader
    believe departments had been checked when they had not."""
    audit_roster.main(["--headless"])
    out = capsys.readouterr().out
    assert "Department was NOT checked" in out
    assert "Edit form" in out


def test_a_scraper_deviation_is_surfaced(portal, monkeypatch, capsys):
    from wtr.core.model import Deviation

    monkeypatch.setattr(audit_roster, "fetch_users", lambda b: (
        [portal_user("oakes")],
        [Deviation("missing_username", "user row", "blank Username; skipped")]))
    audit_roster.main(["--headless"])
    assert "missing_username" in capsys.readouterr().out


def test_it_refuses_without_a_configured_username(portal, monkeypatch, capsys):
    monkeypatch.setattr(audit_roster.config_store, "load", lambda: {"username": ""})
    assert audit_roster.main(["--headless"]) == 2
    assert "No portal username" in capsys.readouterr().out
