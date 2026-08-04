"""Log in to portal.contoso.example once on the shared context.

Vendored from the Incident Report Scraper, verified against this portal.
"""
from __future__ import annotations

import re

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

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

    Success is judged primarily on the URL leaving /login, not on page text.
    The app is an Angular SPA that routes away from /login once authenticated,
    and a URL is a far stronger signal than a substring: a failed-login
    re-render that says "Log In" rather than "Sign in" would slip past a
    text-only check, `login()` would report success while unauthenticated, and
    every downstream scrape would silently harvest a login page. The HTML
    heuristic is kept as a secondary belt-and-braces check.
    """
    page = browser.new_page()
    try:
        page.goto(f"{browser.base}/login", wait_until="domcontentloaded")
        page.get_by_role("textbox", name=re.compile("user", re.I)).fill(username)
        page.get_by_role("textbox", name=re.compile("pass", re.I)).fill(password)
        page.get_by_role("button", name=re.compile(r"^\s*sign in\s*$", re.I)).click()
        # Wait for a CONDITION, never a fixed sleep. A blind delay is too short
        # under load (the check runs against a pre-render page) and pure tax
        # otherwise — the same reason the table scraper waits for content change.
        try:
            page.wait_for_url(lambda url: "/login" not in url,
                              timeout=browser.timeout_ms)
        except PlaywrightTimeoutError:
            raise LoginFailed(
                f"Still on the sign-in page as {username!r} after "
                f"{browser.timeout_ms} ms.") from None
        if looks_like_login(page.content()):
            raise LoginFailed(
                f"Left /login but the page still looks like the sign-in form "
                f"as {username!r}.")
    finally:
        page.close()
