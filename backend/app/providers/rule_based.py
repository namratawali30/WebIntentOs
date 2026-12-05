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
    """Parses supported operational requests using deterministic NLP rules."""

    TIMEZONE = ZoneInfo("Asia/Kolkata")

    PAYMENT_KEYWORDS = {
        "payment",
        "payments",
        "transaction",
        "transactions",
        "charge",
        "charges",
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

    DISALLOWED_MUTATION_PATTERNS = (
        r"\b(?:issue|process|send|initiate|make|execute)\s+(?:a\s+)?(?:refund|transfer|payout)\b",
        r"\brefund\b",
        r"\btransfer\s+(?:money|funds|\$|\d+)\b",
        r"\bdelete\b",
    )

    PAYMENT_STATUS_SYNONYMS = {
        "failed": "failed",
        "bounced": "failed",
        "declined": "failed",
        "unsuccessful": "failed",
        "successful": "successful",
        "succeeded": "successful",
        "settled": "successful",
        "pending": "pending",
    }

    ORDER_STATUS_SYNONYMS = {
        "pending": "pending",
        "processing": "processing",
        "shipped": "shipped",
        "delivered": "delivered",
        "delayed": "delayed",
        "late": "delayed",
        "completed": "completed",
        "fulfilled": "completed",
        "cancelled": "cancelled",
        "canceled": "cancelled",
    }

    MONTH_PATTERN = "|".join(
        calendar.month_name[index]
        for index in range(1, 13)
    )

    def parse(
        self,
        request: IntentParseRequest,
    ) -> IntentParseResponse:
        raw_prompt = request.prompt.strip()
        prompt = raw_prompt.lower()

        if any(re.search(pattern, prompt) for pattern in self.DISALLOWED_MUTATION_PATTERNS):
            return IntentParseResponse(
                intent=IntentType.UNSUPPORTED,
                description="Financial mutations, refunds, transfers, and destructive operations are outside permitted scope.",
                parameters=IntentParameters(),
                steps=[],
                confidence=0.0,
            )

        flag_match = re.search(
            r"\b(?:flag|mark|escalate)\b.*\b(TXN\d{3,10})\b",
            raw_prompt,
            re.IGNORECASE,
        )
        if flag_match:
            return self._parse_flag_transaction(raw_prompt, flag_match.group(1).upper())

        is_payment = self._contains_keyword(prompt, self.PAYMENT_KEYWORDS)
        is_order = self._contains_keyword(prompt, self.ORDER_KEYWORDS)
        is_report = self._contains_keyword(prompt, self.REPORT_KEYWORDS)

        if not (is_payment or is_order or is_report):
            return IntentParseResponse(
                intent=IntentType.UNSUPPORTED,
                description="The requested operation is not supported.",
                parameters=IntentParameters(),
                steps=[],
                confidence=0.0,
            )

        parameters = self._extract_date_parameters(prompt)
        customer = self._extract_customer(raw_prompt)
        if customer:
            parameters = parameters.model_copy(update={"customer": customer})

        if is_payment:
            return self._parse_payment(prompt, parameters)

        if is_order:
            return self._parse_order(prompt, parameters)

        return self._parse_report(prompt, parameters)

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
    def _extract_customer(raw_prompt: str) -> str | None:
        patterns = (
            r"\bcustomer\s+(?:named\s+)?([A-Za-z][A-Za-z0-9_-]{1,40}(?:\s+[A-Z])?)\b",
            r"\bfor\s+([A-Z][a-z]{2,30})(?:'s)?\s+(?:orders?|payments?|transactions?)\b",
        )
        stop_words = {
            "named",
            "details",
            "orders",
            "order",
            "payments",
            "payment",
            "transactions",
            "transaction",
            "all",
            "the",
            "failed",
            "pending",
        }
        for pattern in patterns:
            match = re.search(pattern, raw_prompt, re.IGNORECASE)
            if match:
                candidate = match.group(1).strip()
                if candidate.lower() not in stop_words:
                    return candidate
        return None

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

    @staticmethod
    def _parse_iso_date(raw_date: str) -> date:
        try:
            return date.fromisoformat(raw_date)
        except ValueError as exc:
            raise ValueError(
                f"Invalid calendar date: {raw_date}."
            ) from exc

    def _extract_date_parameters(
        self,
        prompt: str,
    ) -> IntentParameters:
        today = self._today()

        has_today = bool(re.search(r"\btoday\b", prompt))
        has_yesterday = bool(re.search(r"\byesterday\b", prompt))
        has_last_7_days = bool(
            re.search(r"\b(?:last|past)\s+7\s+days\b|\b(?:latest|recent)\b", prompt)
        )
        has_this_month = bool(re.search(r"\bthis\s+month\b", prompt))
        has_last_month = bool(
            re.search(r"\b(?:last|previous)\s+month\b", prompt)
        )

        relative_count = sum(
            [has_today, has_yesterday, has_last_7_days, has_this_month, has_last_month]
        )
        if relative_count > 1:
            raise ValueError(
                "Conflicting relative date expressions were supplied."
            )

        if re.search(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", prompt):
            raise ValueError(
                "Ambiguous numeric date format. Use YYYY-MM-DD or 'DD Month YYYY'."
            )

        iso_range = re.search(
            r"\b(?:(?:from|between)\s+)?(\d{4}-\d{2}-\d{2})\s+(?:to|and)\s+(\d{4}-\d{2}-\d{2})\b",
            prompt,
        )

        explicit_range = re.search(
            r"\b(?:from|between)\s+"
            r"(\d{1,2})\s+([a-z]+)\s+(\d{4})"
            r"\s+(?:to|and)\s+"
            r"(\d{1,2})\s+([a-z]+)\s+(\d{4})\b",
            prompt,
        )

        if relative_count > 0 and (iso_range or explicit_range):
            raise ValueError(
                "Conflicting date expressions were supplied."
            )

        if has_today:
            return IntentParameters(date_from=today, date_to=today)

        if has_yesterday:
            yesterday = today - timedelta(days=1)
            return IntentParameters(date_from=yesterday, date_to=yesterday)

        if has_last_7_days:
            return IntentParameters(
                date_from=today - timedelta(days=6),
                date_to=today,
            )

        if has_this_month:
            last_day = calendar.monthrange(today.year, today.month)[1]
            return IntentParameters(
                month=today.month,
                year=today.year,
                date_from=date(today.year, today.month, 1),
                date_to=date(today.year, today.month, last_day),
            )

        if has_last_month:
            first_of_this_month = date(today.year, today.month, 1)
            last_of_prev_month = first_of_this_month - timedelta(days=1)
            return IntentParameters(
                month=last_of_prev_month.month,
                year=last_of_prev_month.year,
                date_from=date(last_of_prev_month.year, last_of_prev_month.month, 1),
                date_to=last_of_prev_month,
            )

        if iso_range:
            start = self._parse_iso_date(iso_range.group(1))
            end = self._parse_iso_date(iso_range.group(2))

            if start > end:
                raise ValueError(
                    "The start date cannot be later than the end date."
                )

            return IntentParameters(date_from=start, date_to=end)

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

            return IntentParameters(date_from=start, date_to=end)

        if re.search(
            r"\b(?:from|between)\s+(?:\d{4}-\d{2}-\d{2}|\d{1,2}\s+[a-z]+\s+\d{4})\b",
            prompt,
        ):
            raise ValueError(
                "Both start and end dates are required for a date range."
            )

        single_iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", prompt)
        if single_iso:
            target = self._parse_iso_date(single_iso.group(1))
            return IntentParameters(date_from=target, date_to=target)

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

        named_day_month_year = re.search(
            r"\b(\d{1,2})\s+([a-z]+)\s+(\d{4})\b",
            prompt,
        )
        if named_day_month_year:
            month_word = named_day_month_year.group(2).title()
            if month_word in calendar.month_name[1:]:
                target = self._parse_named_date(
                    named_day_month_year.group(1),
                    named_day_month_year.group(2),
                    named_day_month_year.group(3),
                )
                return IntentParameters(date_from=target, date_to=target)

        if re.search(rf"\b({self.MONTH_PATTERN})\b", prompt, re.IGNORECASE):
            raise ValueError(
                "Month filters require a 4-digit year (e.g., 'November 2026')."
            )

        return IntentParameters()

    @staticmethod
    def _extract_status(
        prompt: str,
        synonyms: dict[str, str],
    ) -> str | None:
        matched: set[str] = set()
        for phrase in sorted(synonyms, key=len, reverse=True):
            if re.search(rf"\b{re.escape(phrase)}\b", prompt):
                matched.add(synonyms[phrase])

        if len(matched) > 1:
            raise ValueError(
                f"Conflicting status filters detected: {', '.join(sorted(matched))}."
            )

        return next(iter(matched), None)

    def _parse_flag_transaction(
        self,
        raw_prompt: str,
        transaction_id: str,
    ) -> IntentParseResponse:
        note_match = re.search(
            r"\b(?:note|reason|with\s+note|because)\s*[:\-]?\s*(.+)$",
            raw_prompt,
            re.IGNORECASE,
        )
        note = (
            note_match.group(1).strip().rstrip(".")
            if note_match
            else "Flagged for operational compliance review"
        )
        parameters = IntentParameters(
            transaction_id=transaction_id,
            review_note=note[:300],
        )
        steps = [
            WorkflowStep(
                action="flag_transaction_for_review",
                description=f"Flag transaction {transaction_id} for compliance review and verify DOM state.",
                requires_approval=True,
            ),
        ]
        return IntentParseResponse(
            intent=IntentType.PAYMENT_INVESTIGATION,
            description=f"Flag transaction {transaction_id} for operational review.",
            parameters=parameters,
            steps=steps,
            confidence=0.95,
        )

    def _parse_payment(
        self,
        prompt: str,
        date_parameters: IntentParameters,
    ) -> IntentParseResponse:
        status = self._extract_status(
            prompt,
            self.PAYMENT_STATUS_SYNONYMS,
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

        confidence = 0.96 if (status and date_parameters.date_from) else 0.89

        return IntentParseResponse(
            intent=IntentType.PAYMENT_INVESTIGATION,
            description="Investigate payment transactions using the requested filters.",
            parameters=parameters,
            steps=steps,
            confidence=confidence,
        )

    def _parse_order(
        self,
        prompt: str,
        date_parameters: IntentParameters,
    ) -> IntentParseResponse:
        status = self._extract_status(
            prompt,
            self.ORDER_STATUS_SYNONYMS,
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

        confidence = 0.96 if (status and date_parameters.date_from) else 0.89

        return IntentParseResponse(
            intent=IntentType.ORDER_MANAGEMENT,
            description="Review orders using the requested filters.",
            parameters=parameters,
            steps=steps,
            confidence=confidence,
        )

    def _parse_report(
        self,
        prompt: str,
        date_parameters: IntentParameters,
    ) -> IntentParseResponse:
        if date_parameters.customer is not None:
            date_parameters = date_parameters.model_copy(update={"customer": None})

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

        confidence = 0.95 if date_parameters.date_from else 0.88

        return IntentParseResponse(
            intent=IntentType.OPERATIONAL_REPORTING,
            description="Generate an operational summary for the requested period.",
            parameters=parameters,
            steps=steps,
            confidence=confidence,
        )
