from datetime import date
from typing import Any

from playwright.async_api import Page

from app.automation.dom_inspector import DOMInspector


class ActionHandlers:
    """Executes predefined, read-only operations on the mock dashboard."""

    TRANSACTION_STATUSES = {
        "all",
        "failed",
        "successful",
        "pending",
    }

    ORDER_STATUSES = {
        "all",
        "pending",
        "processing",
        "shipped",
        "delivered",
        "delayed",
        "completed",
        "cancelled",
    }

    def __init__(self) -> None:
        self.inspector = DOMInspector()

    @staticmethod
    def _parameter_dict(parameters: Any) -> dict[str, Any]:
        if hasattr(parameters, "model_dump"):
            values = parameters.model_dump()
        elif isinstance(parameters, dict):
            values = dict(parameters)
        else:
            raise ValueError("Invalid workflow parameters.")

        for key in ("date_from", "date_to"):
            value = values.get(key)

            if isinstance(value, date):
                values[key] = value.isoformat()

        return values

    @staticmethod
    def _validate_date_range(parameters: dict[str, Any]) -> tuple[str, str]:
        date_from = parameters.get("date_from")
        date_to = parameters.get("date_to")

        if bool(date_from) != bool(date_to):
            raise ValueError(
                "Both date_from and date_to are required."
            )

        if not date_from:
            return "", ""

        try:
            start = date.fromisoformat(date_from)
            end = date.fromisoformat(date_to)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                "Dates must use valid YYYY-MM-DD values."
            ) from exc

        if start > end:
            raise ValueError(
                "The start date cannot be later than the end date."
            )

        return start.isoformat(), end.isoformat()

    async def _apply_transaction_filter(
        self,
        page: Page,
        parameters: dict[str, Any],
    ) -> list[dict[str, str]]:
        status = parameters.get("payment_status") or parameters.get(
            "status",
            "all",
        )

        if status is None:
            status = "all"

        if status not in self.TRANSACTION_STATUSES:
            raise ValueError(
                f"Unsupported transaction status: {status}."
            )

        date_from, date_to = self._validate_date_range(parameters)

        await page.locator("#transaction-status").select_option(status)
        await page.locator("#transaction-date-from").fill(date_from)
        await page.locator("#transaction-date-to").fill(date_to)
        await page.locator("#filter-transactions").click()

        return await self.inspector.read_table(
            page,
            "transactions-table",
        )

    async def _apply_order_filter(
        self,
        page: Page,
        parameters: dict[str, Any],
    ) -> list[dict[str, str]]:
        status = parameters.get("order_status", "all")

        if status is None:
            status = "all"

        if status not in self.ORDER_STATUSES:
            raise ValueError(
                f"Unsupported order status: {status}."
            )

        date_from, date_to = self._validate_date_range(parameters)

        await page.locator("#order-status").select_option(status)
        await page.locator("#order-date-from").fill(date_from)
        await page.locator("#order-date-to").fill(date_to)
        await page.locator("#filter-orders").click()

        return await self.inspector.read_table(
            page,
            "orders-table",
        )

    @staticmethod
    def _status_counts(
        records: list[dict[str, str]],
    ) -> dict[str, int]:
        counts: dict[str, int] = {}

        for row in records:
            status = row.get("status", "").lower()
            counts[status] = counts.get(status, 0) + 1

        return counts

    @staticmethod
    def _amount_total(
        records: list[dict[str, str]],
    ) -> float:
        total = 0.0

        for row in records:
            raw_amount = row.get("amount", "0")
            cleaned_amount = (
                raw_amount.replace(",", "")
                .replace("₹", "")
                .strip()
            )

            try:
                total += float(cleaned_amount)
            except ValueError as exc:
                raise ValueError(
                    f"Invalid amount value in dashboard record: {raw_amount}"
                ) from exc

        return round(total, 2)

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
            failure_params = {
                **params,
                "status": "failed",
                "payment_status": None,
            }

            records = await self._apply_transaction_filter(
                page,
                failure_params,
            )

            failures = [
                {
                    "transaction_id": row.get("transaction id", ""),
                    "failure_reason": row.get("failure reason", ""),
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
            records = await self._apply_transaction_filter(
                page,
                params,
            )

            return {
                "action": action_name,
                "total_transactions": len(records),
                "total_amount": self._amount_total(records),
                "status_summary": self._status_counts(records),
                "date_from": params.get("date_from"),
                "date_to": params.get("date_to"),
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
            records = await self._apply_order_filter(
                page,
                params,
            )

            return {
                "action": action_name,
                "total_orders": len(records),
                "status_summary": self._status_counts(records),
                "total_amount": self._amount_total(records),
                "date_from": params.get("date_from"),
                "date_to": params.get("date_to"),
            }

        if action_name in {
            "collect_operational_metrics",
            "generate_operational_report",
        }:
            transactions = await self._apply_transaction_filter(
                page,
                {},
            )

            orders = await self._apply_order_filter(
                page,
                params,
            )

            # Operational reports use the same date range for both datasets.
            # Apply transaction filters again with the requested date range.
            transactions = await self._apply_transaction_filter(
                page,
                {
                    "date_from": params.get("date_from"),
                    "date_to": params.get("date_to"),
                },
            )

            metrics = {
                "transaction_count": len(transactions),
                "order_count": len(orders),
                "failed_transaction_count": sum(
                    row.get("status", "").lower() == "failed"
                    for row in transactions
                ),
                "pending_order_count": sum(
                    row.get("status", "").lower() == "pending"
                    for row in orders
                ),
                "transaction_amount": self._amount_total(transactions),
                "order_amount": self._amount_total(orders),
            }

            if action_name == "collect_operational_metrics":
                return {
                    "action": action_name,
                    **metrics,
                }

            return {
                "action": action_name,
                "report": metrics,
                "date_from": params.get("date_from"),
                "date_to": params.get("date_to"),
            }

        raise ValueError(
            f"No execution handler exists for action '{action_name}'."
        )