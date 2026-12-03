import calendar
import re

from datetime import date, timedelta

from app.providers.base import IntentProvider
from app.schemas.intent import (
    IntentParseRequest,
    IntentParseResponse,
    IntentParameters,
    IntentType,
    WorkflowStep,
)

class RuleBasedIntentProvider:
    """Deterministic interpreter for supported operational prompts."""

    PAYMENT_KEYWORDS = (
        "payment",
        "payments",
        "transaction",
        "transactions",
    )

    ORDER_KEYWORDS = (
        "order",
        "orders",
    )

    REPORT_KEYWORDS = (
        "report",
        "summary",
        "analytics",
        "revenue",
    )

    def parse(
        self,
        request: IntentParseRequest,
    ) -> IntentParseResponse:

        prompt = request.prompt.strip().lower()

        if self._contains_keyword(prompt, self.PAYMENT_KEYWORDS):
            return self._parse_payment(prompt)

        if self._contains_keyword(prompt, self.ORDER_KEYWORDS):
            return self._parse_order(prompt)

        if self._contains_keyword(prompt, self.REPORT_KEYWORDS):
            return self._parse_report(prompt)

        return IntentParseResponse(
            intent=IntentType.UNSUPPORTED,
            description=(
                "The requested operation is not currently supported."
            ),
            parameters=IntentParameters(),
            steps=[],
            confidence=0.0,
        )

    @staticmethod
    def _contains_keyword(
        prompt: str,
        keywords: tuple[str, ...],
    ) -> bool:

        return any(
            re.search(
                rf"\b{re.escape(keyword)}\b",
                prompt,
            )
            for keyword in keywords
        )

    def _extract_date_parameters(
        self,
        prompt: str,
    ) -> dict:

        parameters = {}

        today = date.today()

        if "yesterday" in prompt:
            yesterday = today - timedelta(days=1)

            parameters["date_from"] = yesterday.isoformat()
            parameters["date_to"] = yesterday.isoformat()

            return parameters

        if "today" in prompt:
            parameters["date_from"] = today.isoformat()
            parameters["date_to"] = today.isoformat()

            return parameters

        month_pattern = (
            r"\b("
            + "|".join(calendar.month_name[1:])
            + r")\b"
        )

        month_match = re.search(month_pattern, prompt, re.IGNORECASE)

        if month_match:
            month_name = month_match.group(1).capitalize()
            month_number = list(calendar.month_name).index(month_name)

            parameters["month"] = month_number

            year_match = re.search(
                r"\b(20\d{2})\b",
                prompt,
            )

            if year_match:
                parameters["year"] = int(year_match.group(1))

        return parameters

    
    def _parse_payment(
        self,
        prompt: str,
    ) -> IntentParseResponse:

        parameters = self._extract_date_parameters(prompt)

        payment_status = None

        if "failed" in prompt:
            payment_status = "failed"

        elif "successful" in prompt or "completed" in prompt:
            payment_status = "successful"

        elif "pending" in prompt:
            payment_status = "pending"

        if payment_status:
            parameters["status"] = payment_status

        steps = [
            WorkflowStep(
                action="filter_transactions",
                description="Retrieve matching payment transactions.",
            ),
        ]

        if payment_status == "failed":
            steps.append(
                WorkflowStep(
                    action="retrieve_failure_reasons",
                    description="Retrieve transaction failure details.",
                )
            )
        else:
            steps.append(
                WorkflowStep(
                    action="retrieve_transaction_details",
                    description="Retrieve transaction details.",
                )
            )

        if self._contains_keyword(prompt, self.REPORT_KEYWORDS):
            steps.append(
                WorkflowStep(
                    action="generate_payment_report",
                    description="Generate a payment summary report.",
                )
            )

        return IntentParseResponse(
            intent=IntentType.PAYMENT_INVESTIGATION,
            description="Investigate payment transactions.",
            parameters=IntentParameters(**parameters),
            steps=steps,
            confidence=0.95,
    )


    def _parse_order(
        self,
        prompt: str,
    ) -> IntentParseResponse:

        parameters = self._extract_date_parameters(prompt)

        order_status = None

        if "pending" in prompt:
            order_status = "pending"

        elif "delayed" in prompt:
            order_status = "delayed"

        elif "completed" in prompt:
            order_status = "completed"

        elif "cancelled" in prompt:
            order_status = "cancelled"

        if order_status:
            parameters["order_status"] = order_status

        return IntentParseResponse(
            intent=IntentType.ORDER_MANAGEMENT,
            description="Retrieve and investigate orders.",
            parameters=IntentParameters(**parameters),
            steps=[
                WorkflowStep(
                    action="filter_orders",
                    description="Retrieve matching orders.",
                ),
                WorkflowStep(
                    action="summarize_orders",
                    description="Summarize the matching orders.",
                ),
            ],
            confidence=0.95,
        )

    def _parse_report(
        self,
        prompt: str,
    ) -> IntentParseResponse:

        parameters = self._extract_date_parameters(prompt)

        parameters["report_type"] = "operational_summary"

        return IntentParseResponse(
            intent=IntentType.OPERATIONAL_REPORTING,
            description="Generate an operational summary report.",
            parameters=IntentParameters(**parameters),
            steps=[
                WorkflowStep(
                    action="collect_operational_metrics",
                    description="Collect operational metrics.",
                ),
                WorkflowStep(
                    action="generate_operational_report",
                    description="Generate the operational report.",
                ),
            ],
            confidence=0.90,
        )