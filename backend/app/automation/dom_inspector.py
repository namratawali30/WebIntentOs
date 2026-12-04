from typing import Any

from playwright.async_api import Page


class DOMInspector:
    """Reads structured data from known dashboard tables."""

    async def read_table(
        self,
        page: Page,
        table_id: str,
    ) -> list[dict[str, str]]:

        if table_id not in {
            "transactions-table",
            "orders-table",
        }:
            raise ValueError(
                "DOM inspection is restricted to registered tables."
            )

        table = page.locator(f"#{table_id}")

        await table.wait_for(state="visible")

        headers = await table.locator(
            "thead th"
        ).all_text_contents()

        rows = await table.locator(
            "tbody tr:visible"
        ).all()

        records: list[dict[str, str]] = []

        for row in rows:

            cells = await row.locator("td").all_text_contents()

            if len(cells) != len(headers):
                continue

            record: dict[str, str] = {}

            for index, header in enumerate(headers):
                record[header.strip().lower()] = (
                    cells[index].strip()
                )

            records.append(record)

        return records

    async def count_visible_rows(
        self,
        page: Page,
        table_id: str,
    ) -> int:

        if table_id not in {
            "transactions-table",
            "orders-table",
        }:
            raise ValueError("Unregistered table.")

        return await page.locator(
            f"#{table_id} tbody tr:visible"
        ).count()