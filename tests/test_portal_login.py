from __future__ import annotations

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from wtr.portal.login import LoginFailed, login, looks_like_login
from wtr.store.creds import CredentialMissing, load_password


def test_looks_like_login_detects_the_sign_in_page():
    assert looks_like_login('<h2>Sign In</h2><form action="/login">') is True


def test_looks_like_login_is_false_once_the_app_shell_is_present():
    """The post-login shell carries a floating-dropdown nav the login page lacks."""
    assert looks_like_login('<div class="floating-dropdown">Sign in</div>') is False


def test_looks_like_login_detects_the_login_action_even_without_sign_in_text():
    """The two OR branches are independent signals: a login-page variant that
    renders the form action but not literal "Sign in" copy must still be
    caught, so this must not rely only on the "sign in" branch."""
    assert looks_like_login('<form action="/login/submit">Continue</form>') is True


def test_looks_like_login_shell_guard_also_suppresses_the_login_url_branch():
    """A logged-in page can still reference "/login" (e.g. a logout link that
    redirects back to /login). The floating-dropdown guard must suppress
    *both* OR branches, not just the "sign in" one -- otherwise a page with a
    stray /login link would be misreported as still-on-login."""
    assert looks_like_login(
        '<div class="floating-dropdown">Logout</div><a href="/login">Sign out</a>'
    ) is False


def test_looks_like_login_handles_empty_input():
    assert looks_like_login("") is False
    assert looks_like_login(None) is False


def test_load_password_raises_a_named_error_when_absent(monkeypatch):
    """A missing credential must fail loudly, not return an empty string that
    then gets typed into a login form."""
    import wtr.store.creds as creds
    monkeypatch.setattr(creds.keyring, "get_password", lambda service, user: None)
    with pytest.raises(CredentialMissing) as exc:
        load_password("nobody")
    assert "keyring" in str(exc.value).lower()


def test_load_password_returns_the_secret_without_logging_it(monkeypatch, capsys):
    import wtr.store.creds as creds
    monkeypatch.setattr(creds.keyring, "get_password", lambda service, user: "s3cret")
    assert load_password("AbdulK") == "s3cret"
    captured = capsys.readouterr()
    assert "s3cret" not in captured.out
    assert "s3cret" not in captured.err


def test_login_failed_is_an_exception():
    assert issubclass(LoginFailed, Exception)


# --- PortalBrowser.open() cleanup on partial failure -----------------------
#
# When __enter__ raises, Python never calls __exit__, so close() only runs if
# open() calls it itself before re-raising. These fake out sync_playwright
# entirely -- no real browser process is ever started -- to prove close() is
# actually invoked (and is safe to call) on every partial-failure path.

class _FakePlaywrightHandle:
    """Stands in for the object `sync_playwright().start()` returns."""

    def __init__(self, chromium):
        self.chromium = chromium
        self.stopped = False

    def start(self):
        return self

    def stop(self):
        self.stopped = True


class _FakeChromiumLaunchFails:
    def launch(self, **kwargs):
        raise RuntimeError("no Chrome install on this machine")


class _FakeBrowserHandle:
    def __init__(self, context_factory):
        self._context_factory = context_factory
        self.closed = False

    def new_context(self, **kwargs):
        return self._context_factory(**kwargs)

    def close(self):
        self.closed = True


class _FakeChromiumContextFails:
    def __init__(self, browser):
        self.browser = browser

    def launch(self, **kwargs):
        return self.browser


def test_open_stops_the_driver_when_chromium_launch_fails(monkeypatch):
    """No Chrome install is a realistic failure (channel="chrome" needs a real
    Chrome, separate from `playwright install`). The driver subprocess started
    by sync_playwright().start() must still be stopped, not leaked."""
    import wtr.portal.browser as browser_mod

    fake_pw = _FakePlaywrightHandle(chromium=_FakeChromiumLaunchFails())
    monkeypatch.setattr(browser_mod, "sync_playwright", lambda: fake_pw)

    pb = browser_mod.PortalBrowser("https://example.test")
    with pytest.raises(RuntimeError):
        pb.open()
    assert fake_pw.stopped is True


def test_open_closes_browser_and_driver_when_context_creation_fails(monkeypatch):
    """A later failure (context creation) must clean up everything opened so
    far: both the browser process and the driver, not just the driver."""
    import wtr.portal.browser as browser_mod

    def _context_factory(**kwargs):
        raise RuntimeError("context creation boom")

    fake_browser = _FakeBrowserHandle(_context_factory)
    fake_pw = _FakePlaywrightHandle(chromium=_FakeChromiumContextFails(fake_browser))
    monkeypatch.setattr(browser_mod, "sync_playwright", lambda: fake_pw)

    pb = browser_mod.PortalBrowser("https://example.test")
    with pytest.raises(RuntimeError):
        pb.open()
    assert fake_browser.closed is True
    assert fake_pw.stopped is True


def test_close_is_a_no_op_when_open_was_never_called():
    """close() must not raise if open() never ran at all (both _browser and
    _pw are still None from __init__) -- the guard close() relies on above."""
    import wtr.portal.browser as browser_mod

    pb = browser_mod.PortalBrowser("https://example.test")
    pb.close()  # must not raise


# --- login(): URL is the primary success signal, HTML is the secondary ----
#
# These fake out the Page/PortalBrowser surface login() actually calls, so no
# real browser is launched. They exist because neither wait_for_url's timeout
# path nor the "URL left /login but HTML still looks like it" path was
# exercised by any test before this fix.

class _FakeLocator:
    def fill(self, value):
        pass

    def click(self):
        pass


class _FakeLoginPage:
    def __init__(self, *, times_out: bool = False, content_html: str = ""):
        self._times_out = times_out
        self._content_html = content_html
        self.closed = False

    def goto(self, url, wait_until=None):
        pass

    def get_by_role(self, role, name=None):
        return _FakeLocator()

    def wait_for_url(self, predicate, timeout=None):
        if self._times_out:
            raise PlaywrightTimeoutError("Timeout waiting for URL")

    def content(self):
        return self._content_html

    def close(self):
        self.closed = True


class _FakeLoginBrowser:
    def __init__(self, page, base="https://example.test", timeout_ms=30_000):
        self._page = page
        self.base = base
        self.timeout_ms = timeout_ms

    def new_page(self):
        return self._page


def test_login_raises_when_the_url_never_leaves_login():
    """The primary signal: if wait_for_url times out (still on /login), raise
    LoginFailed regardless of what the page text says. This is the case a
    fixed sleep + text-only check could get wrong."""
    page = _FakeLoginPage(times_out=True)
    browser = _FakeLoginBrowser(page)
    with pytest.raises(LoginFailed):
        login(browser, "AbdulK", "s3cret")
    assert page.closed is True


def test_login_raises_when_url_left_login_but_html_still_looks_like_it():
    """Belt-and-braces: even once the URL check passes, a page that still
    renders sign-in markup must not be reported as a successful login."""
    page = _FakeLoginPage(
        content_html='<h2>Sign in</h2><form action="/login">retry</form>')
    browser = _FakeLoginBrowser(page)
    with pytest.raises(LoginFailed):
        login(browser, "AbdulK", "s3cret")


def test_login_succeeds_when_url_left_login_and_shell_is_present():
    page = _FakeLoginPage(content_html='<div class="floating-dropdown">Welcome</div>')
    browser = _FakeLoginBrowser(page)
    login(browser, "AbdulK", "s3cret")  # must not raise
