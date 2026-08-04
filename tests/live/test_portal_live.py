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


def test_ytd_export_downloads_the_full_set(tmp_path):
    from wtr.portal.browser import PortalBrowser
    from wtr.portal.ledger import REPORT_YTD, export_report, read_raw_records
    from wtr.portal.login import login
    from wtr.store.creds import load_password

    username = "AbdulK"
    with PortalBrowser(PORTAL, headless=True) as browser:
        login(browser, username, load_password(username))
        path = export_report(browser, REPORT_YTD, tmp_path)
    records = read_raw_records(path)
    # A YTD pull was 36,929 rows during recon; assert it is a full set, not a page.
    assert len(records) > 1_000
    assert "TASK_DATE" in records[0]
