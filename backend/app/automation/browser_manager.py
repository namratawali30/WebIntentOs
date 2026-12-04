from contextlib import asynccontextmanager
from typing import AsyncIterator

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    async_playwright,
)


class BrowserManager:
    """
    Creates an isolated Chromium session for each execution.

    Browser access is restricted to the local mock dashboard.
    """

    BASE_URL = "http://127.0.0.1:8000"

    ALLOWED_ORIGINS = {
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    }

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
                )

                async def restrict_requests(route):
                    request_url = route.request.url

                    if request_url.startswith("http://") or (
                        request_url.startswith("https://")
                    ):
                        from urllib.parse import urlsplit

                        parsed = urlsplit(request_url)

                        origin = (
                            f"{parsed.scheme}://{parsed.netloc}"
                        )

                        if origin not in self.ALLOWED_ORIGINS:
                            await route.abort()
                            return

                    await route.continue_()

                await context.route(
                    "**/*",
                    restrict_requests,
                )

                page = await context.new_page()

                page.set_default_timeout(10000)

                yield page

            finally:
                if context is not None:
                    await context.close()

                await browser.close()