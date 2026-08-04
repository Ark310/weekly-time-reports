from __future__ import annotations

import pytest

from wtr.portal.login import LoginFailed, looks_like_login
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
