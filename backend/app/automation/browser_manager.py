from contextlib import asynccontextmanager
import logging
import os
from typing import AsyncIterator
from urllib.parse import urlsplit

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    async_playwright,
)

logger = logging.getLogger(__name__)


class BrowserManager:
    """
    Creates an isolated Chromium session for each execution.

    Browser access is strictly restricted to the configured mock dashboard
    origin and path prefix.
    """

    DEFAULT_DASHBOARD_URL = "http://127.0.0.1:8000/mock-operations/"
    ALLOWED_PATH_PREFIX = "/mock-operations/"
    DEFAULT_TIMEOUT_MS = 10000

    def __init__(self, dashboard_url: str | None = None) -> None:
        raw_url = dashboard_url or os.getenv(
            "WEBINTENTOS_DASHBOARD_URL",
            self.DEFAULT_DASHBOARD_URL,
        )
        parsed = urlsplit(raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Configured dashboard URL is invalid.")

        self.dashboard_origin = f"{parsed.scheme}://{parsed.netloc}".lower()
        self.allowed_origins = {self.dashboard_origin}
        self.allowed_path_prefix = parsed.path or self.ALLOWED_PATH_PREFIX
        if not self.allowed_path_prefix.endswith("/"):
            self.allowed_path_prefix = f"{self.allowed_path_prefix}/"

    def is_url_allowed(self, url: str) -> bool:
        """Return True only if URL matches an allowed origin and dashboard path."""
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"}:
            return False

        if not parsed.netloc:
            return False

        origin = f"{parsed.scheme}://{parsed.netloc}".lower()
        if origin not in self.allowed_origins:
            return False

        path = parsed.path or "/"
        allowed_base = self.allowed_path_prefix.rstrip("/")
        return path == allowed_base or path.startswith(self.allowed_path_prefix)

    @asynccontextmanager
    async def session(self) -> AsyncIterator[Page]:
        async with async_playwright() as playwright:
            browser: Browser = await playwright.chromium.launch(
                headless=True,
            )

            context: BrowserContext | None = None

            try:
                context = await browser.new_context(
                    accept_downloads=False,
                    ignore_https_errors=False,
                    bypass_csp=False,
                    service_workers="block",
                )

                async def restrict_requests(route) -> None:
                    request_url = route.request.url
                    if not self.is_url_allowed(request_url):
                        logger.warning(
                            "Blocked disallowed browser request to %s",
                            urlsplit(request_url)._replace(query="", fragment="").geturl(),
                        )
                        await route.abort()
                        return

                    await route.continue_()

                await context.route("**/*", restrict_requests)

                page = await context.new_page()
                page.set_default_timeout(self.DEFAULT_TIMEOUT_MS)
                page.set_default_navigation_timeout(self.DEFAULT_TIMEOUT_MS)

                yield page

            finally:
                if context is not None:
                    try:
                        await context.close()
                    except Exception:
                        logger.debug("Error closing browser context during cleanup.", exc_info=True)

                try:
                    await browser.close()
                except Exception:
                    logger.debug("Error closing browser during cleanup.", exc_info=True)
