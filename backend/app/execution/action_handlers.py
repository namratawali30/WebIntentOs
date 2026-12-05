from datetime import date
from typing import Any

from playwright.async_api import TimeoutError as PlaywrightTimeoutError

from app.automation.dom_inspector import DOMInspector
from app.schemas.execution import VerificationCheck

Page = Any


class StateVerificationError(RuntimeError):
    """Raised when independent DOM verification detects a post-action mismatch."""


class ActionHandlers:
    """Executes predefined, permission-controlled operations on the mock dashboard."""

    ALLOWED_SELECTORS = {
        "#transaction-status",
        "#transaction-customer",
        "#transaction-date-from",
        "#transaction-date-to",
        "#filter-transactions",
        "#order-status",
        "#order-customer",
        "#order-date-from",
        "#order-date-to",
        "#filter-orders",
        "#review-txn-id",
        "#review-note",
        "#submit-review",
    }

    SELECTOR_TIMEOUT_MS = 5000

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

    async def _require_selector(self, page: Page, selector: str) -> Any:
        if selector not in self.ALLOWED_SELECTORS:
            raise ValueError(f"Selector '{selector}' is not permitted.")

        locator = page.locator(selector)
        try:
            await locator.wait_for(
                state="visible",
                timeout=self.SELECTOR_TIMEOUT_MS,
            )
        except PlaywrightTimeoutError as exc:
            raise RuntimeError(
                f"Required dashboard control '{selector}' is missing or unavailable."
            ) from exc

        return locator

    async def _verify_table_filter_state(
        self,
        page: Page,
        table_id: str,
        count_selector: str,
        expected_status: str,
        expected_customer: str,
        date_from: str,
        date_to: str,
        records: list[dict[str, str]],
    ) -> list[VerificationCheck]:
        checks: list[VerificationCheck] = []

        # 1. Verify dashboard message did not report a client-side rejection
        msg_locator = page.locator("#dashboard-message")
        if await msg_locator.count() > 0:
            msg_text = (await msg_locator.inner_text()).strip()
            has_error_msg = any(
                err in msg_text.lower()
                for err in ("please provide both", "cannot be later", "unable to")
            )
            checks.append(
                VerificationCheck(
                    name=f"{table_id}_status_message",
                    passed=not has_error_msg,
                    detail=msg_text or "Status message verified.",
                )
            )
            if has_error_msg:
                raise StateVerificationError(
                    f"Dashboard rejected filter state: {msg_text}"
                )

        # 2. Verify DOM record count footer matches extracted rows
        count_locator = page.locator(count_selector)
        if await count_locator.count() > 0:
            count_text = (await count_locator.inner_text()).strip()
            expected_prefix = f"Showing {len(records)} "
            count_matches = count_text.startswith(expected_prefix)
            checks.append(
                VerificationCheck(
                    name=f"{table_id}_count_consistency",
                    passed=count_matches,
                    detail=f"Footer='{count_text}', Extracted={len(records)}",
                )
            )
            if not count_matches:
                raise StateVerificationError(
                    f"Table counter mismatch: '{count_text}' vs {len(records)} extracted rows."
                )

        # 3. Independently verify every extracted row satisfies status/customer/date filters
        for row in records:
            row_status = row.get("status", "").strip().lower()
            if expected_status != "all" and row_status != expected_status:
                raise StateVerificationError(
                    f"Row status '{row_status}' does not match requested filter '{expected_status}'."
                )

            if expected_customer:
                row_customer = row.get("customer", "").strip().lower()
                if expected_customer.lower() not in row_customer:
                    raise StateVerificationError(
                        f"Row customer '{row_customer}' does not match '{expected_customer}'."
                    )

            if date_from and date_to:
                row_date = row.get("date", "").strip()
                if not (date_from <= row_date <= date_to):
                    raise StateVerificationError(
                        f"Row date '{row_date}' falls outside [{date_from}, {date_to}]."
                    )

        checks.append(
            VerificationCheck(
                name=f"{table_id}_row_filter_invariants",
                passed=True,
                detail=f"All {len(records)} extracted row(s) satisfied filter constraints.",
            )
        )
        return checks

    async def _apply_transaction_filter(
        self,
        page: Page,
        parameters: dict[str, Any],
    ) -> tuple[list[dict[str, str]], list[VerificationCheck]]:
        payment_status = parameters.get("payment_status")
        legacy_status = parameters.get("status")

        if (
            payment_status is not None
            and legacy_status is not None
            and payment_status != legacy_status
        ):
            raise ValueError(
                "Conflicting transaction status parameters."
            )

        status = (
            payment_status
            if payment_status is not None
            else legacy_status
        )

        if status is None:
            status = "all"

        if status not in self.TRANSACTION_STATUSES:
            raise ValueError(
                f"Unsupported transaction status: {status}."
            )

        customer = (parameters.get("customer") or "").strip()
        date_from, date_to = self._validate_date_range(parameters)

        status_select = await self._require_selector(page, "#transaction-status")
        date_from_input = await self._require_selector(page, "#transaction-date-from")
        date_to_input = await self._require_selector(page, "#transaction-date-to")
        filter_button = await self._require_selector(page, "#filter-transactions")

        customer_locator = page.locator("#transaction-customer")
        if await customer_locator.count() > 0:
            await customer_locator.fill(customer)
        elif customer:
            raise RuntimeError(
                "Required dashboard control '#transaction-customer' is missing or unavailable."
            )

        await status_select.select_option(status)
        await date_from_input.fill(date_from)
        await date_to_input.fill(date_to)
        await filter_button.click()

        records = await self.inspector.read_table(
            page,
            "transactions-table",
        )
        checks = await self._verify_table_filter_state(
            page=page,
            table_id="transactions-table",
            count_selector="#transaction-count",
            expected_status=status,
            expected_customer=customer,
            date_from=date_from,
            date_to=date_to,
            records=records,
        )
        return records, checks

    async def _apply_order_filter(
        self,
        page: Page,
        parameters: dict[str, Any],
    ) -> tuple[list[dict[str, str]], list[VerificationCheck]]:
        status = parameters.get("order_status", "all")

        if status is None:
            status = "all"

        if status not in self.ORDER_STATUSES:
            raise ValueError(
                f"Unsupported order status: {status}."
            )

        customer = (parameters.get("customer") or "").strip()
        date_from, date_to = self._validate_date_range(parameters)

        status_select = await self._require_selector(page, "#order-status")
        date_from_input = await self._require_selector(page, "#order-date-from")
        date_to_input = await self._require_selector(page, "#order-date-to")
        filter_button = await self._require_selector(page, "#filter-orders")

        customer_locator = page.locator("#order-customer")
        if await customer_locator.count() > 0:
            await customer_locator.fill(customer)
        elif customer:
            raise RuntimeError(
                "Required dashboard control '#order-customer' is missing or unavailable."
            )

        await status_select.select_option(status)
        await date_from_input.fill(date_from)
        await date_to_input.fill(date_to)
        await filter_button.click()

        records = await self.inspector.read_table(
            page,
            "orders-table",
        )
        checks = await self._verify_table_filter_state(
            page=page,
            table_id="orders-table",
            count_selector="#order-count",
            expected_status=status,
            expected_customer=customer,
            date_from=date_from,
            date_to=date_to,
            records=records,
        )
        return records, checks

    async def _flag_transaction(
        self,
        page: Page,
        parameters: dict[str, Any],
    ) -> dict[str, Any]:
        txn_id = (parameters.get("transaction_id") or "").strip().upper()
        review_note = (parameters.get("review_note") or "").strip()
        if not txn_id or not review_note:
            raise ValueError(
                "Both transaction_id and review_note are required to flag a transaction."
            )

        txn_input = await self._require_selector(page, "#review-txn-id")
        note_input = await self._require_selector(page, "#review-note")
        submit_btn = await self._require_selector(page, "#submit-review")

        await txn_input.fill(txn_id)
        await note_input.fill(review_note)
        await submit_btn.click()

        # Independently verify DOM state reflects the persisted review flag
        badge_locator = page.locator(
            f'#transactions-table tbody tr[data-txn-id="{txn_id}"] .review-cell .status-flagged'
        )
        try:
            await badge_locator.wait_for(
                state="visible",
                timeout=self.SELECTOR_TIMEOUT_MS,
            )
        except PlaywrightTimeoutError as exc:
            msg_text = ""
            if await page.locator("#dashboard-message").count() > 0:
                msg_text = (await page.locator("#dashboard-message").inner_text()).strip()
            raise StateVerificationError(
                f"Post-write verification failed for {txn_id}: {msg_text or 'flag badge did not appear in DOM.'}"
            ) from exc

        badge_text = (await badge_locator.inner_text()).strip()
        if review_note.lower() not in badge_text.lower():
            raise StateVerificationError(
                f"Post-write verification mismatch for {txn_id}: expected '{review_note}', got '{badge_text}'."
            )

        return {
            "action": "flag_transaction_for_review",
            "transaction_id": txn_id,
            "review_status": "flagged",
            "review_note": review_note,
            "verified_dom_badge": badge_text,
            "verification_checks": [
                VerificationCheck(
                    name="post_write_dom_review_badge",
                    passed=True,
                    detail=f"Verified DOM badge '{badge_text}' on row {txn_id}.",
                ).model_dump()
            ],
        }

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
            records, checks = await self._apply_transaction_filter(
                page,
                params,
            )

            return {
                "action": action_name,
                "record_count": len(records),
                "records": records,
                "verification_checks": [c.model_dump() for c in checks],
            }

        if action_name == "retrieve_failure_reasons":
            failure_params = {
                **params,
                "status": "failed",
                "payment_status": None,
            }

            records, checks = await self._apply_transaction_filter(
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
                "verification_checks": [c.model_dump() for c in checks],
            }

        if action_name == "retrieve_transaction_details":
            records, checks = await self._apply_transaction_filter(
                page,
                params,
            )

            return {
                "action": action_name,
                "record_count": len(records),
                "transactions": records,
                "verification_checks": [c.model_dump() for c in checks],
            }

        if action_name == "generate_payment_report":
            records, checks = await self._apply_transaction_filter(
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
                "verification_checks": [c.model_dump() for c in checks],
            }

        if action_name == "flag_transaction_for_review":
            return await self._flag_transaction(page, params)

        if action_name == "filter_orders":
            records, checks = await self._apply_order_filter(
                page,
                params,
            )

            return {
                "action": action_name,
                "record_count": len(records),
                "orders": records,
                "verification_checks": [c.model_dump() for c in checks],
            }

        if action_name == "summarize_orders":
            records, checks = await self._apply_order_filter(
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
                "verification_checks": [c.model_dump() for c in checks],
            }

        if action_name in {
            "collect_operational_metrics",
            "generate_operational_report",
        }:
            date_filter = {
                "date_from": params.get("date_from"),
                "date_to": params.get("date_to"),
            }

            transactions, tx_checks = await self._apply_transaction_filter(
                page,
                date_filter,
            )

            orders, ord_checks = await self._apply_order_filter(
                page,
                date_filter,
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
            all_checks = [c.model_dump() for c in (*tx_checks, *ord_checks)]

            if action_name == "collect_operational_metrics":
                return {
                    "action": action_name,
                    **metrics,
                    "verification_checks": all_checks,
                }

            return {
                "action": action_name,
                "report": metrics,
                "date_from": params.get("date_from"),
                "date_to": params.get("date_to"),
                "verification_checks": all_checks,
            }

        raise ValueError(
            f"No execution handler exists for action '{action_name}'."
        )
