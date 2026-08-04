"""Playwright lifecycle: one browser, one shared context, a page per caller.

One context means the login cookie is shared, so every adapter can open its own
page without re-authenticating.
"""
from __future__ import annotations

from types import TracebackType

from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright


class PortalBrowser:
    def __init__(self, base: str, headless: bool = True, timeout_ms: int = 30_000) -> None:
        self.base = base.rstrip("/")
        self.headless = headless
        self.timeout_ms = timeout_ms
        self._pw = None
        self._browser: Browser | None = None
        self.context: BrowserContext | None = None

    def open(self) -> "PortalBrowser":
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(
            headless=self.headless, channel="chrome")
        self.context = self._browser.new_context(
            accept_downloads=True, ignore_https_errors=True)
        self.context.set_default_timeout(self.timeout_ms)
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
