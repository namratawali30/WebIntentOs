from playwright.async_api import Page


class BrowserNavigation:
    """Allows navigation only to the configured mock dashboard."""

    DASHBOARD_URL = (
        "http://127.0.0.1:8000/mock-operations/"
    )

    async def open_dashboard(self, page: Page) -> None:

        response = await page.goto(
            self.DASHBOARD_URL,
            wait_until="domcontentloaded",
        )

        if response is None or not response.ok:
            raise RuntimeError(
                "Unable to load the mock operations dashboard."
            )

        await page.locator(
            "#transactions-table"
        ).wait_for(state="visible")

        await page.locator(
            "#orders-table"
        ).wait_for(state="visible")