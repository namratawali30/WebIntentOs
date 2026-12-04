from typing import Any

from playwright.async_api import Page

from app.automation.dom_inspector import DOMInspector


class ActionHandlers:
    """Executes predefined, read-only operations on the mock dashboard."""

    def __init__(self):
        self.inspector = DOMInspector()

    @staticmethod
    def _parameter_dict(parameters: Any) -> dict:
        if hasattr(parameters, "model_dump"):
            return parameters.model_dump()

        if isinstance(parameters, dict):
            return parameters

        return {}

    async def _apply_transaction_filter(
        self,
        page: Page,
        parameters: dict,
    ) -> list[dict[str, str]]:

        status = parameters.get("status", "all")

        allowed_statuses = {
            "all",
            "failed",
            "successful",
            "pending",
        }

        if status not in allowed_statuses:
            status = "all"

        await page.locator(
            "#transaction-status"
        ).select_option(status)

        await page.locator(
            "#filter-transactions"
        ).click()

        return await self.inspector.read_table(
            page,
            "transactions-table",
        )

    async def _apply_order_filter(
        self,
        page: Page,
        parameters: dict,
    ) -> list[dict[str, str]]:

        status = parameters.get(
            "order_status",
            parameters.get("status", "all"),
        )

        allowed_statuses = {
            "all",
            "pending",
            "processing",
            "shipped",
            "delivered",
        }

        if status not in allowed_statuses:
            status = "all"

        await page.locator(
            "#order-status"
        ).select_option(status)

        await page.locator(
            "#filter-orders"
        ).click()

        return await self.inspector.read_table(
            page,
            "orders-table",
        )

    async def execute(
        self,
        action_name: str,
        page: Page,
        parameters: Any,
    ) -> dict[str, Any]:

        params = self._parameter_dict(parameters)

        if action_name == "filter_transactions":

            records = await self._apply_transaction_filter(
                page,
                params,
            )

            return {
                "action": action_name,
                "record_count": len(records),
                "records": records,
            }

        if action_name == "retrieve_failure_reasons":

            records = await self._apply_transaction_filter(
                page,
                {"status": "failed"},
            )

            failures = [
                {
                    "transaction_id": row.get(
                        "transaction id", ""
                    ),
                    "failure_reason": row.get(
                        "failure reason", ""
                    ),
                }
                for row in records
            ]

            return {
                "action": action_name,
                "record_count": len(failures),
                "failure_reasons": failures,
            }

        if action_name == "retrieve_transaction_details":

            records = await self._apply_transaction_filter(
                page,
                params,
            )

            return {
                "action": action_name,
                "record_count": len(records),
                "transactions": records,
            }

        if action_name == "generate_payment_report":

            records = await self.inspector.read_table(
                page,
                "transactions-table",
            )

            amounts = [
                float(row["amount"])
                for row in records
            ]

            status_counts: dict[str, int] = {}

            for row in records:
                status = row["status"].lower()
                status_counts[status] = (
                    status_counts.get(status, 0) + 1
                )

            return {
                "action": action_name,
                "total_transactions": len(records),
                "total_amount": sum(amounts),
                "status_summary": status_counts,
            }

        if action_name == "filter_orders":

            records = await self._apply_order_filter(
                page,
                params,
            )

            return {
                "action": action_name,
                "record_count": len(records),
                "orders": records,
            }

        if action_name == "summarize_orders":

            records = await self.inspector.read_table(
                page,
                "orders-table",
            )

            status_counts: dict[str, int] = {}

            for row in records:
                status = row["status"].lower()
                status_counts[status] = (
                    status_counts.get(status, 0) + 1
                )

            return {
                "action": action_name,
                "total_orders": len(records),
                "status_summary": status_counts,
            }

        if action_name == "collect_operational_metrics":

            transactions = await self.inspector.read_table(
                page,
                "transactions-table",
            )

            orders = await self.inspector.read_table(
                page,
                "orders-table",
            )

            return {
                "action": action_name,
                "transaction_count": len(transactions),
                "order_count": len(orders),
                "failed_transaction_count": sum(
                    row["status"].lower() == "failed"
                    for row in transactions
                ),
                "pending_order_count": sum(
                    row["status"].lower() == "pending"
                    for row in orders
                ),
            }

        if action_name == "generate_operational_report":

            transactions = await self.inspector.read_table(
                page,
                "transactions-table",
            )

            orders = await self.inspector.read_table(
                page,
                "orders-table",
            )

            return {
                "action": action_name,
                "report": {
                    "total_transactions": len(transactions),
                    "total_orders": len(orders),
                    "failed_transactions": sum(
                        row["status"].lower() == "failed"
                        for row in transactions
                    ),
                    "pending_orders": sum(
                        row["status"].lower() == "pending"
                        for row in orders
                    ),
                },
            }

        raise ValueError(
            f"No execution handler exists for action '{action_name}'."
        )