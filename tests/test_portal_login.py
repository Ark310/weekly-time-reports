from __future__ import annotations

import pytest
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from wtr.portal.login import LoginFailed, login, looks_like_login
from wtr.store.creds import CredentialMissing, load_password


SIGN_IN_PAGE = ('<h2>Sign In</h2><form action="/login">'
                '<input id="username"><input id="password" type="password">'
                '</form>')


def test_looks_like_login_detects_the_sign_in_page():
    """Now by POSITIVE evidence -- the form's own password box, which no other
    screen renders -- rather than by the absence of a nav class."""
    assert looks_like_login(SIGN_IN_PAGE) is True


def test_looks_like_login_is_false_once_the_app_shell_is_present():
    """The post-login shell carries a floating-dropdown nav the login page lacks."""
    assert looks_like_login('<div class="floating-dropdown">Sign in</div>') is False


def test_a_login_href_alone_is_no_longer_enough_to_claim_the_sign_in_page():
    """The expectation here is INVERTED on purpose, and it is the whole point of
    the change. A bare "/login" reference used to be sufficient evidence -- but
    that is also exactly what a sign-out link looks like on a signed-in page, so
    the old rule turned successful sign-ins into LoginFailed. With two-factor
    live that costs an authenticator code on every run, not a free re-run."""
    assert looks_like_login('<form action="/login/submit">Continue</form>') is False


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
    def __init__(self, *, times_out: bool = False, content_html: str = "",
                 url: str = "https://example.test/dashboard"):
        self._times_out = times_out
        self._content_html = content_html
        # login() reads this to spot the two-factor challenge. Defaulting to a
        # signed-in URL keeps these pre-2FA cases testing exactly what they did.
        self.url = url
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
    page = _FakeLoginPage(content_html=SIGN_IN_PAGE)
    browser = _FakeLoginBrowser(page)
    with pytest.raises(LoginFailed):
        login(browser, "AbdulK", "s3cret")


def test_login_succeeds_when_url_left_login_and_shell_is_present():
    page = _FakeLoginPage(content_html='<div class="floating-dropdown">Welcome</div>')
    browser = _FakeLoginBrowser(page)
    login(browser, "AbdulK", "s3cret")  # must not raise


# --- two-factor -----------------------------------------------------------
#
# Ported from the resource matrix project (rmx/portal/login.py), which signs in
# through this same portal's 2FA. The portal states the code "expires in 30
# seconds", which drives the whole shape: the code is fetched through a callback
# at the moment it is needed, never collected up front.
#
# None of these touch the real portal.

class _FakeTwoFactorPage:
    """Goes /login -> /2fa/verify -> /dashboard, refusing codes until `accepts`.

    Models the one thing that makes this flow hard to get right: a wrong code
    and an expired one are the SAME observation -- still on /2fa/verify.
    """

    def __init__(self, *, accepts: str = "123456", refuse_first: int = 0,
                 error_text: str = "", asks_for_code: bool = True,
                 shell: str = '<div class="floating-dropdown">Welcome</div>'):
        self._accepts = accepts
        self._refuse_first = refuse_first
        self._error_text = error_text
        self._shell = shell
        self.url = "https://example.test/login"
        self.submitted: list[str] = []
        self.closed = False
        self._asks = asks_for_code

    # -- the sign-in half, same surface the existing fakes offer
    def goto(self, url, wait_until=None):
        pass

    def get_by_role(self, role, name=None):
        return _FakeLocator()

    def wait_for_url(self, predicate, timeout=None):
        if self._asks:
            self.url = "https://example.test/2fa/verify"
        else:
            self.url = "https://example.test/dashboard"

    # -- the two-factor half
    def fill(self, selector, value, timeout=None):
        self.submitted.append(value)

    def click(self, selector):
        if len(self.submitted) <= self._refuse_first:
            return                               # still on /2fa/verify
        if self.submitted[-1] == self._accepts:
            self.url = "https://example.test/dashboard"

    def wait_for_timeout(self, ms):
        pass

    def query_selector(self, selector):
        if not self._error_text or "/2fa/verify" not in self.url:
            return None
        return _FakeErrorElement(self._error_text)

    def content(self):
        return self._shell

    def close(self):
        self.closed = True


class _FakeErrorElement:
    def __init__(self, text):
        self._text = text

    def inner_text(self):
        return self._text


def test_a_portal_without_two_factor_still_signs_in_unchanged():
    """The regression guard. 2FA must be additive: an account the portal does
    not challenge signs in exactly as it did before, with no provider needed."""
    page = _FakeTwoFactorPage(asks_for_code=False)
    login(_FakeLoginBrowser(page), "AbdulK", "s3cret")     # must not raise
    assert page.submitted == []


def test_the_two_factor_page_is_never_mistaken_for_a_successful_sign_in():
    """The live bug this change closes. Success is judged on the URL leaving
    /login -- and '/2fa/verify' does not contain '/login', so before this the
    portal's code page passed as success and every downstream scrape harvested
    it. With no provider it must fail, loudly, never silently succeed."""
    page = _FakeTwoFactorPage()
    with pytest.raises(LoginFailed) as exc:
        login(_FakeLoginBrowser(page), "AbdulK", "s3cret")
    assert "two-factor" in str(exc.value).lower()


def test_a_code_is_asked_for_only_when_the_portal_asks_and_then_submitted():
    page = _FakeTwoFactorPage(accepts="123456")
    asked = []

    def provider(attempt, reason=""):
        asked.append((attempt, reason))
        return "123456"

    login(_FakeLoginBrowser(page), "AbdulK", "s3cret", code_provider=provider)
    assert page.submitted == ["123456"]
    assert asked == [(1, "")]


def test_a_refused_code_is_retried_with_a_fresh_one():
    """30 seconds is short enough that a code can expire while it is typed.
    Losing a whole run to that would be a poor way to treat the operator."""
    page = _FakeTwoFactorPage(accepts="222222", refuse_first=1)
    codes = iter(["111111", "222222"])

    login(_FakeLoginBrowser(page), "AbdulK", "s3cret",
          code_provider=lambda attempt, reason="": next(codes))
    assert page.submitted == ["111111", "222222"]


def test_the_retry_prompt_carries_the_portal_s_own_words():
    """A wrong code and an expired one look identical from here, so the prompt
    used to guess -- and told someone who had simply been slow that they had
    mistyped."""
    page = _FakeTwoFactorPage(accepts="222222", refuse_first=1,
                              error_text="That code has expired")
    reasons = []

    def provider(attempt, reason=""):
        reasons.append(reason)
        return "222222" if attempt > 1 else "111111"

    login(_FakeLoginBrowser(page), "AbdulK", "s3cret", code_provider=provider)
    assert reasons[0] == ""
    assert "expired" in reasons[1].lower()


def test_cancelling_the_prompt_stops_the_run_without_burning_more_codes():
    page = _FakeTwoFactorPage()
    with pytest.raises(LoginFailed) as exc:
        login(_FakeLoginBrowser(page), "AbdulK", "s3cret",
              code_provider=lambda attempt, reason="": None)
    assert "cancel" in str(exc.value).lower()
    assert page.submitted == []


def test_three_refusals_give_up_and_name_the_expiry():
    from wtr.portal.login import MAX_CODE_ATTEMPTS

    page = _FakeTwoFactorPage(accepts="999999")
    with pytest.raises(LoginFailed) as exc:
        login(_FakeLoginBrowser(page), "AbdulK", "s3cret",
              code_provider=lambda attempt, reason="": "000000")
    assert len(page.submitted) == MAX_CODE_ATTEMPTS
    assert "30" in str(exc.value)


def test_no_provider_says_what_to_do_instead_of_failing_blankly():
    """This is the unattended path: the weekly --headless-email task has no way
    to answer, and the message is the only thing anyone will see."""
    page = _FakeTwoFactorPage()
    with pytest.raises(LoginFailed) as exc:
        login(_FakeLoginBrowser(page), "AbdulK", "s3cret")
    assert "run report" in str(exc.value).lower()


def test_a_one_argument_provider_is_still_supported():
    """Inspected rather than guessed at with a TypeError fallback: a TypeError
    raised INSIDE a provider would be mistaken for the wrong arity and prompt
    the operator twice for one attempt."""
    page = _FakeTwoFactorPage(accepts="123456")
    login(_FakeLoginBrowser(page), "AbdulK", "s3cret",
          code_provider=lambda attempt: "123456")
    assert page.submitted == ["123456"]


def test_reason_for_prefers_the_portal_s_wording_over_the_clock():
    from wtr.portal.login import reason_for

    assert reason_for("Invalid code", 30_000) == "Invalid code"


def test_reason_for_blames_the_clock_when_the_portal_says_nothing():
    from wtr.portal.login import LIKELY_EXPIRED_MS, reason_for

    assert "expired" in reason_for("", LIKELY_EXPIRED_MS)
    assert reason_for("", 1_000) == "refused"


def test_the_password_never_reaches_the_two_factor_failure_message():
    page = _FakeTwoFactorPage(accepts="999999")
    with pytest.raises(LoginFailed) as exc:
        login(_FakeLoginBrowser(page), "AbdulK", "s3cret",
              code_provider=lambda attempt, reason="": "000000")
    assert "s3cret" not in str(exc.value)
