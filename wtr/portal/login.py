"""Log in to portal.contoso.example once on the shared context.

Vendored from the Incident Report Scraper, verified against this portal.
"""
from __future__ import annotations

import re

from wtr.portal.browser import PortalBrowser


class LoginFailed(Exception):
    """The portal still shows the sign-in page after submitting credentials."""


def looks_like_login(html: str | None) -> bool:
    """True when the page is still the sign-in form.

    The post-login shell contains a floating-dropdown nav, so its presence is
    the signal that authentication actually took.
    """
    h = (html or "").lower()
    return ("sign in" in h or "/login" in h) and "floating-dropdown" not in h


def login(browser: PortalBrowser, username: str, password: str) -> None:
    """Authenticate on the shared context. Raises LoginFailed on failure.

    The password is used and discarded; it is never logged, and it is not
    included in the exception message.
    """
    page = browser.new_page()
    try:
        page.goto(f"{browser.base}/login", wait_until="domcontentloaded")
        page.get_by_role("textbox", name=re.compile("user", re.I)).fill(username)
        page.get_by_role("textbox", name=re.compile("pass", re.I)).fill(password)
        page.get_by_role("button", name=re.compile(r"^\s*sign in\s*$", re.I)).click()
        page.wait_for_load_state("domcontentloaded")
        page.wait_for_timeout(2_000)
        if looks_like_login(page.content()):
            raise LoginFailed(f"Still on the sign-in page as {username!r}.")
    finally:
        page.close()
