"""Read the Contoso user list from /admin/users.

Observed: 14 columns -- Username | Name | Organization | Email | Admin |
Project Admin | Active | External | Forced Project | Default Query |
Notifications | Last Login | Created By | Actions. 298 active users across
30 organisations, 78 of them Contoso. There is NO Organization filter on
the table, so filtering happens client-side, here.

SAFETY: the row actions are "Edit User" and "Delete User". This module
clicks NEITHER -- it reads the list only. Every retained row is checked for
Organization == "Contoso" (exact match) first, because the table holds 220
other people's staff across 29 other organisations who must never be
retained or reported on.

Department is NOT on this page; it lives behind the per-user Edit form,
which this module does not open. The roster store (a later task) carries
department instead.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from wtr.core.model import Deviation
from wtr.portal.paging import USERS_PAGER, cell, header_index
from wtr.portal.table import read_all_rows

if TYPE_CHECKING:
    # Type-only: fetch_users() below never constructs a PortalBrowser, only
    # calls methods on one it's handed. A real import here would drag
    # playwright into every caller of this module -- including wtr.cli,
    # which must stay importable (e.g. for --help) without Playwright
    # installed. See wtr/portal/browser.py for the module that actually
    # needs it.
    from wtr.portal.browser import PortalBrowser

USERS_PATH = "/admin/users"
CONTOSO = "Contoso"


@dataclass(frozen=True)
class PortalUser:
    """One row of the Contoso user list. Department is deliberately absent -- see module docstring."""

    username: str
    display_name: str
    organization: str
    active: bool


def parse_user_rows(rows: Sequence[Sequence[str]], headers: Sequence[str]
                    ) -> tuple[list[PortalUser], list[Deviation]]:
    """Return the Contoso users only. Other organisations are dropped silently."""
    index = header_index(headers)
    users: list[PortalUser] = []
    deviations: list[Deviation] = []
    for row in rows:
        organization = cell(row, index, "Organization")
        if organization != CONTOSO:
            continue                    # another company's staff -- not ours
        username = cell(row, index, "Username")
        if not username:
            deviations.append(Deviation(
                "missing_username", "user row",
                "a Contoso row had a blank Username; skipped"))
            continue
        users.append(PortalUser(
            username=username,
            display_name=cell(row, index, "Name"),
            organization=organization,
            active=cell(row, index, "Active").lower() == "active"))
    return users, deviations


def fetch_users(browser: PortalBrowser) -> tuple[list[PortalUser], list[Deviation]]:
    """Page the whole user list and return the Contoso rows.

    Reads the table only -- never clicks Edit User or Delete User.
    """
    page = browser.new_page()
    try:
        page.goto(f"{browser.base}{USERS_PATH}", wait_until="domcontentloaded")
        headers, rows = read_all_rows(page, key_header="Username", pager=USERS_PAGER)
    finally:
        page.close()
    return parse_user_rows(rows, headers)
