import calendar
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.schemas.intent import (
    IntentParameters,
    IntentParseRequest,
    IntentParseResponse,
    IntentType,
    WorkflowStep,
)


class RuleBasedIntentProvider:
    """Parses supported operational requests using deterministic rules."""

    TIMEZONE = ZoneInfo("Asia/Kolkata")

    PAYMENT_KEYWORDS = {
        "payment",
        "payments",
        "transaction",
        "transactions",
    }

    ORDER_KEYWORDS = {
        "order",
        "orders",
    }

    REPORT_KEYWORDS = {
        "report",
        "summary",
        "analytics",
        "revenue",
    }

    PAYMENT_STATUSES = {
        "failed",
        "successful",
        "pending",
    }

    ORDER_STATUSES = {
        "pending",
        "processing",
        "shipped",
        "delivered",
        "delayed",
        "completed",
        "cancelled",
    }

    MONTH_PATTERN = "|".join(
        calendar.month_name[index]
        for index in range(1, 13)
    )

    def parse(
        self,
        request: IntentParseRequest,
    ) -> IntentParseResponse:
        prompt = request.prompt.strip().lower()

        parameters = self._extract_date_parameters(prompt)

        if self._contains_keyword(prompt, self.PAYMENT_KEYWORDS):
            return self._parse_payment(prompt, parameters)

        if self._contains_keyword(prompt, self.ORDER_KEYWORDS):
            return self._parse_order(prompt, parameters)

        if self._contains_keyword(prompt, self.REPORT_KEYWORDS):
            return self._parse_report(prompt, parameters)

        return IntentParseResponse(
            intent=IntentType.UNSUPPORTED,
            description="The requested operation is not supported.",
            parameters=IntentParameters(),
            steps=[],
            confidence=0.0,
        )

    @staticmethod
    def _contains_keyword(
        text: str,
        keywords: set[str],
    ) -> bool:
        return any(
            re.search(
                rf"\b{re.escape(keyword)}\b",
                text,
            )
            for keyword in keywords
        )

    @classmethod
    def _today(cls) -> date:
        return datetime.now(cls.TIMEZONE).date()

    @staticmethod
    def _parse_named_date(
        day: str,
        month: str,
        year: str,
    ) -> date:
        try:
            return date(
                int(year),
                list(calendar.month_name).index(month.title()),
                int(day),
            )
        except (ValueError, IndexError) as exc:
            raise ValueError(
                f"Invalid calendar date: {day} {month} {year}."
            ) from exc

    def _extract_date_parameters(
        self,
        prompt: str,
    ) -> IntentParameters:
        today = self._today()

        if re.search(r"\btoday\b", prompt):
            return IntentParameters(
                date_from=today,
                date_to=today,
            )

        if re.search(r"\byesterday\b", prompt):
            yesterday = today - timedelta(days=1)

            return IntentParameters(
                date_from=yesterday,
                date_to=yesterday,
            )

        explicit_range = re.search(
            r"\b(?:from|between)\s+"
            r"(\d{1,2})\s+([a-z]+)\s+(\d{4})"
            r"\s+(?:to|and)\s+"
            r"(\d{1,2})\s+([a-z]+)\s+(\d{4})\b",
            prompt,
        )

        if explicit_range:
            start = self._parse_named_date(
                explicit_range.group(1),
                explicit_range.group(2),
                explicit_range.group(3),
            )

            end = self._parse_named_date(
                explicit_range.group(4),
                explicit_range.group(5),
                explicit_range.group(6),
            )

            if start > end:
                raise ValueError(
                    "The start date cannot be later than the end date."
                )

            return IntentParameters(
                date_from=start,
                date_to=end,
            )

        month_match = re.search(
            rf"\b({self.MONTH_PATTERN})\s+(20\d{{2}})\b",
            prompt,
            re.IGNORECASE,
        )

        if month_match:
            month = list(calendar.month_name).index(
                month_match.group(1).title()
            )
            year = int(month_match.group(2))

            last_day = calendar.monthrange(year, month)[1]

            return IntentParameters(
                month=month,
                year=year,
                date_from=date(year, month, 1),
                date_to=date(year, month, last_day),
            )

        return IntentParameters()

    @staticmethod
    def _extract_status(
        prompt: str,
        statuses: set[str],
    ) -> str | None:
        for status in sorted(statuses, key=len, reverse=True):
            if re.search(
                rf"\b{re.escape(status)}\b",
                prompt,
            ):
                return status

        return None

    def _parse_payment(
        self,
        prompt: str,
        date_parameters: IntentParameters,
    ) -> IntentParseResponse:
        status = self._extract_status(
            prompt,
            self.PAYMENT_STATUSES,
        )

        parameters = date_parameters.model_copy(
            update={"status": status}
        )

        steps = [
            WorkflowStep(
                action="filter_transactions",
                description="Filter transactions using the requested status and date range.",
            )
        ]

        if status == "failed":
            steps.append(
                WorkflowStep(
                    action="retrieve_failure_reasons",
                    description="Retrieve failure reasons for matching failed transactions.",
                )
            )
        else:
            steps.append(
                WorkflowStep(
                    action="retrieve_transaction_details",
                    description="Retrieve details for matching transactions.",
                )
            )

        if self._contains_keyword(prompt, self.REPORT_KEYWORDS):
            steps.append(
                WorkflowStep(
                    action="generate_payment_report",
                    description="Generate a report using the filtered payment transactions.",
                )
            )

        return IntentParseResponse(
            intent=IntentType.PAYMENT_INVESTIGATION,
            description="Investigate payment transactions using the requested filters.",
            parameters=parameters,
            steps=steps,
            confidence=0.95,
        )

    def _parse_order(
        self,
        prompt: str,
        date_parameters: IntentParameters,
    ) -> IntentParseResponse:
        status = self._extract_status(
            prompt,
            self.ORDER_STATUSES,
        )

        parameters = date_parameters.model_copy(
            update={"order_status": status}
        )

        steps = [
            WorkflowStep(
                action="filter_orders",
                description="Filter orders using the requested status and date range.",
            ),
            WorkflowStep(
                action="summarize_orders",
                description="Summarize the matching orders.",
            ),
        ]

        return IntentParseResponse(
            intent=IntentType.ORDER_MANAGEMENT,
            description="Review orders using the requested filters.",
            parameters=parameters,
            steps=steps,
            confidence=0.95,
        )

    def _parse_report(
        self,
        prompt: str,
        date_parameters: IntentParameters,
    ) -> IntentParseResponse:
        parameters = date_parameters.model_copy(
            update={"report_type": "operational_summary"}
        )

        steps = [
            WorkflowStep(
                action="collect_operational_metrics",
                description="Collect operational metrics for the requested date range.",
            ),
            WorkflowStep(
                action="generate_operational_report",
                description="Generate an operational report from the filtered records.",
            ),
        ]

        return IntentParseResponse(
            intent=IntentType.OPERATIONAL_REPORTING,
            description="Generate an operational summary for the requested period.",
            parameters=parameters,
            steps=steps,
            confidence=0.95,
        )