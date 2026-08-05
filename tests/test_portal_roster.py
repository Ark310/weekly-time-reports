from __future__ import annotations

from wtr.portal.roster import CONTOSO, PortalUser, parse_user_rows

HEADERS = ["Username", "Name", "Organization", "Email", "Admin", "Project Admin",
           "Active", "External", "Forced Project", "Default Query",
           "Notifications", "Last Login", "Created By", "Actions"]
ROWS = [
    ["a.brooks", "Cameron Brooks", "Woodgrove Bank", "user@woodgrove.example", "", "", "Active",
     "", "Business Modeling", "Open Tickets", "", "01/06/2026", "hjacobs", ""],
    ["a.kendall", "Dawson Kendall", "Contoso", "-", "", "", "Active", "", "-",
     "open tickets", "", "07/29/2026", "vera", ""],
    ["A.Patel", "Duarte Patel", "Contoso", "user@contoso.example", "", "", "Active",
     "", "-", "Tickets Due Response", "", "07/29/2026", "vance", ""],
    ["admin", "System", "Contoso", "-", "", "", "Inactive", "", "-", "-", "",
     "-", "-", ""],
]


def test_only_contoso_users_are_retained():
    """The list holds 298 people across 30 organisations -- other companies'
    staff must never be retained."""
    users, _ = parse_user_rows(ROWS, HEADERS)
    assert {u.username for u in users} == {"a.kendall", "A.Patel", "admin"}
    assert all(u.organization == CONTOSO for u in users)


def test_a_non_contoso_row_is_dropped_silently_not_flagged():
    """Other orgs are not anomalies -- they are simply not ours."""
    _, devs = parse_user_rows(ROWS, HEADERS)
    assert devs == []


def test_organization_match_is_exact_not_case_insensitive_or_a_substring():
    """The brief calls for Organization == "Contoso" as an exact match. A
    differently-cased value or a superset name (a real org someone could
    register) must be dropped like any other non-Contoso row -- a
    normalizing `.lower()` or substring check would wrongly retain these."""
    variants = ROWS + [
        ["z.contoso", "Case Variant", "CONTOSO", "-", "", "", "Active",
         "", "-", "-", "", "-", "-", ""],
        ["z.holding", "Substring Variant", "Contoso Holdings", "-", "", "",
         "Active", "", "-", "-", "", "-", "-", ""],
    ]
    users, devs = parse_user_rows(variants, HEADERS)
    assert devs == []
    assert {u.username for u in users} == {"a.kendall", "A.Patel", "admin"}


def test_display_name_is_captured_for_the_ds_attendance_mapping():
    """The Name column supplies the full-name mapping the old attendance
    workbook keyed on: moretti = Moretti Zion."""
    users, _ = parse_user_rows(ROWS, HEADERS)
    patel = next(u for u in users if u.username == "A.Patel")
    assert patel.display_name == "Duarte Patel"


def test_active_is_parsed_as_a_bool():
    users, _ = parse_user_rows(ROWS, HEADERS)
    by_name = {u.username: u for u in users}
    assert by_name["a.kendall"].active is True
    assert by_name["admin"].active is False


def test_a_blank_username_is_flagged():
    bad = ROWS + [["", "Nobody", "Contoso", "-", "", "", "Active", "", "-", "-",
                   "", "-", "-", ""]]
    users, devs = parse_user_rows(bad, HEADERS)
    assert [d.kind for d in devs] == ["missing_username"]
    assert len(users) == 3


def test_a_blank_username_on_a_non_contoso_row_is_dropped_without_deviation():
    """Organization is checked before Username. If that order were ever
    reversed, another company's blank-username row would wrongly surface as
    our missing_username deviation -- exactly the kind of leak the brief's
    "dropped silently" rule exists to prevent."""
    bad = ROWS + [["", "Nobody Foreign", "Woodgrove Bank", "-", "", "", "Active",
                   "", "-", "-", "", "-", "-", ""]]
    users, devs = parse_user_rows(bad, HEADERS)
    assert devs == []
    assert len(users) == 3


def test_portal_user_is_frozen():
    import dataclasses
    import pytest
    u = PortalUser("x", "X", CONTOSO, True)
    with pytest.raises(dataclasses.FrozenInstanceError):
        u.username = "y"  # type: ignore[misc]


def test_columns_are_read_by_name():
    """The only guard that positional reads have not crept in.

    This table has 14 columns and every read goes through `cell()` by header
    name. Username, Name, Organization, and Active are each moved to a
    different position than the canonical order, and each of the four
    produced fields is asserted against a distinct expected value (Active
    is boolean, so only its two possible values exist -- consistent with
    the precedent in test_portal_holidays.py's analogous test, where
    entry_type is likewise a two-valued field). A purely positional read
    would land the wrong cell in at least one field and fail this test.
    """
    reordered_headers = ["Organization", "Email", "Active", "Admin", "Name",
                          "Project Admin", "Username", "External",
                          "Forced Project", "Default Query", "Notifications",
                          "Last Login", "Created By", "Actions"]
    reordered = [["Contoso", "user@contoso.example", "Active", "", "Yuri Milan", "",
                  "z.milan", "", "-", "-", "", "-", "-", ""]]
    users, devs = parse_user_rows(reordered, reordered_headers)
    assert devs == []
    assert len(users) == 1
    user = users[0]
    assert user.username == "z.milan"
    assert user.display_name == "Yuri Milan"
    assert user.organization == "Contoso"
    assert user.active is True
