"""Log in to portal.contoso.example once on the shared context, including two-factor.

The flow is username and password, then a 6-digit authenticator code. The portal
states the code "expires in 30 seconds", which drives the whole design -- the
code is fetched through a callback at the moment it is needed, never collected
up front. A code gathered before the browser has even started is stale before it
can be submitted.

The two-factor half is ported from the resource matrix project
(`rmx/portal/login.py`), which signs in through this same portal's 2FA. Ported
faithfully rather than reinterpreted: its timings are the ones proven against the
live page, and this half cannot be exercised offline.

The password is used and discarded. It never reaches a log, an exception
message, or the screen.
"""
from __future__ import annotations

import inspect
import re
import time
from collections.abc import Callable

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from wtr.portal.browser import PortalBrowser

TWO_FACTOR_PATH = "/2fa/verify"

# The code box carries no id or name; the placeholder is what identifies it.
CODE_FIELD = "input[placeholder='000000']"
VERIFY_BUTTON = "button:has-text('Verify')"

# A fixed settle, deliberately, and the one place in this module that uses one.
# A refusal has no positive condition to wait for -- the URL changes only on
# SUCCESS -- so waiting on a condition would cost the full timeout on every
# refused code while saving nothing on a good one.
SETTLE_MS = 1200
MAX_CODE_ATTEMPTS = 3

# The code box gets its own short timeout instead of the context's 30_000ms.
# Inheriting that default meant a slow-rendering 2FA page could spend the code's
# entire 30 second life waiting for the input to appear, submit it dead, and then
# tell the operator their code was "refused". Failing fast and asking for a fresh
# one is the honest outcome.
CODE_FIELD_TIMEOUT_MS = 5_000

# Past this, a refusal is far more likely to be age than a typo. The portal
# states 30 seconds; the gap is measured from the moment the operator handed the
# code over, not from the click.
LIKELY_EXPIRED_MS = 25_000

# A callable given the attempt number, and optionally why the last one was
# refused, returning a code or None to give up. Both shapes are supported --
# (attempt) and (attempt, reason).
CodeProvider = Callable[..., "str | None"]


class LoginFailed(Exception):
    """The portal still shows the sign-in page after submitting credentials."""


def needs_two_factor(url: str) -> bool:
    return TWO_FACTOR_PATH in (url or "")


# Positive evidence that this page IS the sign-in form: its own password box,
# which no other screen renders. The old rule was the opposite shape -- the words
# "sign in" or "/login" anywhere in the HTML, minus one nav class -- and its
# failure direction is the expensive one. A post-login page carrying a "/login"
# href in a sign-out link, or the words "sign in" in a hidden menu, plus a
# renamed nav class, would turn a SUCCESSFUL sign-in into LoginFailed. Before
# two-factor that cost a re-run; now it costs an authenticator code, on every
# run, until someone edits this file.
LOGIN_FORM_MARKS = ('id="password"', "id='password'", 'name="password"')

# ...and evidence that it is not. Checked FIRST, so a change-password screen
# inside the app can never be read as the sign-in page.
SIGNED_IN_MARKS = ("floating-dropdown", "sign out", "log out", "/logout")


def looks_like_login(html: str | None) -> bool:
    """True when the page is still the sign-in form.

    Secondary to the URL, which stays the primary signal. This exists for the
    case where the portal leaves /login but re-renders the form anyway, and it
    now says yes only on something it can point at.
    """
    text = (html or "").lower()
    if any(mark in text for mark in SIGNED_IN_MARKS):
        return False
    return any(mark in text for mark in LOGIN_FORM_MARKS) and "sign in" in text


# Scoped to where a form's own complaint lives. Document-wide, the first match is
# whatever red-styled chrome the page happens to carry -- a required-field
# asterisk, a stale toast, a nav badge -- and that text is then reported to the
# operator as "what the portal said". Someone whose code merely expired would be
# told something else entirely, and act on it.
ERROR_SELECTORS = (
    "form [role=alert]", "[role=alert]", "form .invalid-feedback",
    "form .text-red-500", "form .text-red-600", "form .error",
)


def _error_text(page) -> str:
    """Whatever the FORM says went wrong, if anything.

    Read generically rather than matched against a known string -- the app should
    not break the day the portal rewords its own error -- but from the alert
    region in preference order, and never from an empty element. An empty match
    used to end the search, so a real message further down was never reached.
    """
    for selector in ERROR_SELECTORS:
        try:
            found = page.query_selector(selector)
        except Exception:                          # noqa: BLE001 - best effort
            continue
        if found is None:
            continue
        try:
            said = (found.inner_text() or "").strip()
        except Exception:                          # noqa: BLE001 - best effort
            continue
        if said:
            return said[:200]
    return ""


def reason_for(said: str, elapsed_ms: int) -> str:
    """Why the code was refused, in words the operator can act on.

    A wrong code and an expired one produce the identical observation -- still on
    /2fa/verify -- so every prompt used to guess, and told someone who was simply
    slow that they had mistyped. The portal's own wording wins when it gives any;
    otherwise the measured gap decides.
    """
    if said:
        return said
    if elapsed_ms >= LIKELY_EXPIRED_MS:
        return (f"probably expired - {elapsed_ms // 1000} seconds passed "
                f"before it reached the portal")
    return "refused"


def _submit_code(page, code: str, since: float) -> int:
    """Submit the code; return how long it took to get there, in ms.

    Measured from `since`, the moment the operator handed the code over. The 30
    second clock started when they read it off their phone, not at this click.
    """
    page.fill(CODE_FIELD, code, timeout=CODE_FIELD_TIMEOUT_MS)
    page.click(VERIFY_BUTTON)
    submitted_ms = int((time.monotonic() - since) * 1000)
    page.wait_for_timeout(SETTLE_MS)
    return submitted_ms


def _ask(code_provider: CodeProvider, attempt: int, reason: str):
    """Call a provider that takes (attempt) or (attempt, reason).

    The shape is inspected rather than guessed at with a TypeError fallback: a
    TypeError raised INSIDE a provider would otherwise be mistaken for the wrong
    arity and the provider called a second time, prompting the operator twice for
    one attempt.
    """
    try:
        parameters = inspect.signature(code_provider).parameters.values()
    except (TypeError, ValueError):
        return code_provider(attempt)

    positional = [p for p in parameters
                  if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                                inspect.Parameter.POSITIONAL_OR_KEYWORD)]
    takes_more = any(p.kind is inspect.Parameter.VAR_POSITIONAL
                     for p in parameters)
    if len(positional) >= 2 or takes_more:
        return code_provider(attempt, reason)
    return code_provider(attempt)


def _do_two_factor(page, code_provider: CodeProvider | None) -> None:
    """Ask for a code and submit it, retrying while the portal refuses."""
    if code_provider is None:
        raise LoginFailed(
            "The portal asked for a two-factor code and there is no way to "
            "supply one here. Open the app and press Run report, which prompts "
            "for it.")

    reason = ""
    for attempt in range(1, MAX_CODE_ATTEMPTS + 1):
        code = _ask(code_provider, attempt, reason)
        if not code:
            raise LoginFailed("Two-factor verification was cancelled.")

        # The clock starts HERE, not at the click: the seconds spent filling a
        # slow-rendering field come out of the code's 30, and they used to be
        # unmeasured, so nobody could tell a stale code from a wrong one.
        handed_over = time.monotonic()
        elapsed_ms = _submit_code(page, str(code).strip(), handed_over)

        if not needs_two_factor(page.url):
            return

        # Read the portal's own words NOW, while they are still on screen. Read
        # only after all three attempts, a "code expired" message has already
        # been replaced and discarded.
        reason = reason_for(_error_text(page), elapsed_ms)

    raise LoginFailed(
        f"The code was refused {MAX_CODE_ATTEMPTS} times. It expires after 30 "
        f"seconds, so enter the newest one your authenticator shows."
        + (f" The last attempt: {reason}." if reason else ""))


def login(browser: PortalBrowser, username: str, password: str,
          code_provider: CodeProvider | None = None) -> None:
    """Authenticate on the shared context. Raises LoginFailed on failure.

    The password is used and discarded; it is never logged, and it is not
    included in the exception message.

    Success is judged primarily on the URL leaving /login, not on page text. The
    app is an Angular SPA that routes away from /login once authenticated, and a
    URL is a far stronger signal than a substring: a failed-login re-render that
    says "Log In" rather than "Sign in" would slip past a text-only check,
    `login()` would report success while unauthenticated, and every downstream
    scrape would silently harvest a login page. The HTML heuristic is kept as a
    secondary belt-and-braces check.

    Two-factor is checked EXPLICITLY rather than left to that rule, because
    "/2fa/verify" does not contain "/login": the code page satisfies the URL test
    on its own, so without this the portal's challenge read as a successful
    sign-in and every downstream scrape harvested the code page.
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

        if needs_two_factor(page.url):
            _do_two_factor(page, code_provider)

        if needs_two_factor(page.url):
            raise LoginFailed("Two-factor verification did not complete.")

        if looks_like_login(page.content()):
            raise LoginFailed(
                f"Left /login but the page still looks like the sign-in form "
                f"as {username!r}.")
    finally:
        page.close()
