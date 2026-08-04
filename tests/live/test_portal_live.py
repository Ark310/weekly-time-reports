"""Opt-in live checks. Deselected by default; run with: pytest -m live"""
from __future__ import annotations

import pytest

pytestmark = pytest.mark.live

PORTAL = "https://portal.contoso.example"


def test_login_succeeds_against_the_real_portal():
    from wtr.portal.browser import PortalBrowser
    from wtr.portal.login import login
    from wtr.store.creds import load_password

    username = "AbdulK"
    with PortalBrowser(PORTAL, headless=True) as browser:
        login(browser, username, load_password(username))
        page = browser.new_page()
        page.goto(f"{PORTAL}/dashboard/dynamic", wait_until="domcontentloaded")
        assert "/login" not in page.url
        page.close()
