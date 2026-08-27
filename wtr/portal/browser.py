"""Playwright lifecycle: one browser, one shared context, a page per caller.

One context means the login cookie is shared, so every adapter can open its own
page without re-authenticating.
"""
from __future__ import annotations

from types import TracebackType

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright


class PortalBrowser:
    def __init__(self, base: str, headless: bool = True, timeout_ms: int = 30_000,
                 slow_mo_ms: int = 0) -> None:
        self.base = base.rstrip("/")
        self.headless = headless
        self.timeout_ms = timeout_ms
        # Deliberate lag between actions, for the visible sessions the operator
        # watches. A headless-speed run through a form-bearing page is over before
        # anyone can see where it went, let alone stop it -- and "I could not see
        # the window" is not a complaint to answer with "it was there, briefly".
        # Zero by default, so every existing caller is unchanged.
        self.slow_mo_ms = slow_mo_ms
        self._pw = None
        self._browser: Browser | None = None
        self.context: BrowserContext | None = None

    def open(self) -> "PortalBrowser":
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(
                headless=self.headless, channel="chrome",
                slow_mo=self.slow_mo_ms,
                args=[] if self.headless else ["--start-maximized"])
            # accept_downloads is required: the ledger adapter captures an
            # Export CSV download on this context. TLS verification is NOT
            # disabled — we submit real credentials over this connection.
            # no_viewport lets --start-maximized actually fill the screen; with a
            # fixed viewport Chrome opens maximised and then renders a small page
            # inside it, which looks like a window that did not really open.
            self.context = self._browser.new_context(
                accept_downloads=True,
                no_viewport=not self.headless)
            self.context.set_default_timeout(self.timeout_ms)
        except Exception:
            # When __enter__ raises, Python never calls __exit__, so close()
            # would never run and the driver subprocess would leak. This is a
            # realistic path, not a theoretical one: channel="chrome" needs a
            # real Google Chrome install, separate from `playwright install`.
            self.close()
            raise
        return self

    def new_page(self) -> Page:
        if self.context is None:
            raise RuntimeError("PortalBrowser.open() must be called first")
        page = self.context.new_page()
        page.set_default_timeout(self.timeout_ms)
        return page

    def close(self) -> None:
        for closer in (lambda: self._browser.close() if self._browser else None,
                       lambda: self._pw.stop() if self._pw else None):
            try:
                closer()
            except Exception:
                pass

    def __enter__(self) -> "PortalBrowser":
        return self.open()

    def __exit__(self, exc_type: type[BaseException] | None,
                 exc: BaseException | None, tb: TracebackType | None) -> None:
        self.close()
