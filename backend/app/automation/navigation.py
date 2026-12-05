import os
from urllib.parse import urlsplit

from playwright.async_api import Page


class BrowserNavigation:
    """Allows navigation only to the configured mock operations dashboard."""

    DASHBOARD_URL = "http://127.0.0.1:8000/mock-operations/"
    NAVIGATION_TIMEOUT_MS = 10000

    def __init__(self, dashboard_url: str | None = None) -> None:
        raw_url = dashboard_url or os.getenv(
            "WEBINTENTOS_DASHBOARD_URL",
            self.DASHBOARD_URL,
        )
        parsed = urlsplit(raw_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Configured dashboard URL is invalid.")

        if parsed.username or parsed.password:
            raise ValueError("Dashboard URL must not embed credentials.")

        self.dashboard_url = raw_url
        self.allowed_origin = f"{parsed.scheme}://{parsed.netloc}".lower()
        path = parsed.path or "/mock-operations/"
        if not path.endswith("/"):
            path = f"{path}/"
        self.allowed_path_prefix = path

    def validate_destination(self, url: str) -> str:
        """Verify that a target or final URL remains within the trusted dashboard."""
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("Navigation destination uses a disallowed URL scheme.")

        if parsed.username or parsed.password:
            raise ValueError("Navigation destination must not contain credentials.")

        origin = f"{parsed.scheme}://{parsed.netloc}".lower()
        if origin != self.allowed_origin:
            raise ValueError("Navigation destination is outside the trusted origin.")

        path = parsed.path or "/"
        base_path = self.allowed_path_prefix.rstrip("/")
        if not (path == base_path or path.startswith(self.allowed_path_prefix)):
            raise ValueError("Navigation destination is outside the dashboard path.")

        return url

    async def open_dashboard(self, page: Page) -> None:
        target_url = self.validate_destination(self.dashboard_url)

        response = await page.goto(
            target_url,
            wait_until="domcontentloaded",
            timeout=self.NAVIGATION_TIMEOUT_MS,
        )

        if response is None or not response.ok:
            raise RuntimeError(
                "Unable to load the mock operations dashboard."
            )

        try:
            self.validate_destination(response.url)
            self.validate_destination(page.url)
        except ValueError as exc:
            raise RuntimeError(
                "Dashboard navigation redirected to an untrusted destination."
            ) from exc

        await page.locator("#transactions-table").wait_for(
            state="visible",
            timeout=self.NAVIGATION_TIMEOUT_MS,
        )
        await page.locator("#orders-table").wait_for(
            state="visible",
            timeout=self.NAVIGATION_TIMEOUT_MS,
        )
