from datetime import date
import re
from typing import Any

from app.schemas.intent import IntentParameters, IntentType


class ParameterValidationError(ValueError):
    """Raised when workflow parameters do not match the requested intent."""


class WorkflowParameterValidator:
    """Validates intent-specific workflow parameters."""

    PAYMENT_STATUSES = {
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

    REPORT_TYPES = {
        "operational_summary",
    }

    @staticmethod
    def _as_parameters(parameters: Any) -> IntentParameters:
        try:
            if isinstance(parameters, IntentParameters):
                return IntentParameters.model_validate(
                    parameters.model_dump()
                )

            if hasattr(parameters, "model_dump"):
                return IntentParameters.model_validate(
                    parameters.model_dump()
                )

            if isinstance(parameters, dict):
                return IntentParameters.model_validate(parameters)

        except Exception as exc:
            raise ParameterValidationError(
                f"Invalid workflow parameters: {exc}"
            ) from exc

        raise ParameterValidationError(
            "Workflow parameters have an unsupported format."
        )

    def validate(
        self,
        intent: IntentType,
        parameters: Any,
    ) -> IntentParameters:
        params = self._as_parameters(parameters)

        self._validate_dates(params)

        if intent == IntentType.PAYMENT_INVESTIGATION:
            self._validate_payment(params)

        elif intent == IntentType.ORDER_MANAGEMENT:
            self._validate_order(params)

        elif intent == IntentType.OPERATIONAL_REPORTING:
            self._validate_report(params)

        else:
            raise ParameterValidationError(
                "The requested intent is not supported."
            )

        return params

    def normalize_parameters(
        self,
        intent: IntentType,
        parameters: Any,
    ) -> dict[str, Any]:
        """Validate parameters and normalize date values into ISO strings."""
        params = self.validate(intent, parameters)
        normalized = params.model_dump()

        for key in ("date_from", "date_to"):
            value = normalized.get(key)
            if isinstance(value, date):
                normalized[key] = value.isoformat()

        return normalized

    @staticmethod
    def _validate_dates(params: IntentParameters) -> None:
        if (params.date_from is None) != (params.date_to is None):
            raise ParameterValidationError(
                "A date range must include both a start date and an end date."
            )

        if (
            params.date_from is not None
            and params.date_to is not None
            and params.date_from > params.date_to
        ):
            raise ParameterValidationError(
                "The start date cannot be later than the end date."
            )

        if params.month is not None and not 1 <= params.month <= 12:
            raise ParameterValidationError(
                "Month must be between 1 and 12."
            )

        if params.year is not None and not 2000 <= params.year <= 2100:
            raise ParameterValidationError(
                "Year must be between 2000 and 2100."
            )

        if (
            params.date_from is not None
            and params.date_to is not None
            and params.month is not None
            and (
                params.date_from.month != params.month
                or params.date_to.month != params.month
            )
        ):
            raise ParameterValidationError(
                "The date range does not match the specified month."
            )

        if (
            params.date_from is not None
            and params.date_to is not None
            and params.year is not None
            and (
                params.date_from.year != params.year
                or params.date_to.year != params.year
            )
        ):
            raise ParameterValidationError(
                "The date range does not match the specified year."
            )

    def _validate_payment(self, params: IntentParameters) -> None:
        if params.order_status is not None:
            raise ParameterValidationError(
                "Order status cannot be used for payment investigations."
            )

        status = params.payment_status or params.status

        if (
            params.payment_status is not None
            and params.status is not None
            and params.payment_status != params.status
        ):
            raise ParameterValidationError(
                "Conflicting payment status parameters were supplied."
            )

        if status is not None and status not in self.PAYMENT_STATUSES:
            raise ParameterValidationError(
                f"Unsupported payment status '{status}'. "
                f"Allowed values: {', '.join(sorted(self.PAYMENT_STATUSES))}."
            )

        if (
            params.transaction_id is not None
            and not re.fullmatch(r"TXN\d{3,10}", params.transaction_id)
        ):
            raise ParameterValidationError(
                "Transaction ID must follow the TXN#### format."
            )

        if (
            params.payment_id is not None
            and not re.fullmatch(r"pay_[A-Za-z0-9]{6,40}", params.payment_id)
        ):
            raise ParameterValidationError(
                "Payment ID must follow the pay_* format."
            )

        if (
            params.refund_id is not None
            and not re.fullmatch(r"rfnd_[A-Za-z0-9]{6,40}", params.refund_id)
        ):
            raise ParameterValidationError(
                "Refund ID must follow the rfnd_* format."
            )

        if (
            params.order_id is not None
            and not re.fullmatch(r"order_[A-Za-z0-9]{6,40}", params.order_id)
        ):
            raise ParameterValidationError(
                "Order ID must follow the order_* format."
            )

        if params.review_note is not None and params.transaction_id is None:
            raise ParameterValidationError(
                "A transaction_id is required when supplying a review_note."
            )

        if (
            params.report_type is not None
            and params.report_type != "payment_summary"
        ):
            raise ParameterValidationError(
                "Unsupported payment report type."
            )

    def _validate_order(self, params: IntentParameters) -> None:
        if params.payment_status is not None:
            raise ParameterValidationError(
                "Payment status cannot be used for order management."
            )

        if params.status is not None:
            raise ParameterValidationError(
                "Use order_status for order management workflows."
            )

        if params.transaction_id is not None or params.review_note is not None:
            raise ParameterValidationError(
                "Transaction review parameters cannot be used for order management."
            )

        if (
            params.order_status is not None
            and params.order_status not in self.ORDER_STATUSES
        ):
            raise ParameterValidationError(
                f"Unsupported order status '{params.order_status}'. "
                f"Allowed values: {', '.join(sorted(self.ORDER_STATUSES))}."
            )

        if params.report_type is not None:
            raise ParameterValidationError(
                "Report type cannot be used for order management."
            )

    def _validate_report(self, params: IntentParameters) -> None:
        if params.status is not None or params.payment_status is not None:
            raise ParameterValidationError(
                "Payment status filters cannot be used for operational reports."
            )

        if params.order_status is not None:
            raise ParameterValidationError(
                "Order status filters cannot be used for operational reports."
            )

        if (
            params.customer is not None
            or params.transaction_id is not None
            or params.review_note is not None
        ):
            raise ParameterValidationError(
                "Entity-specific filters cannot be used for operational reports."
            )

        if (
            params.report_type is not None
            and params.report_type not in self.REPORT_TYPES
        ):
            raise ParameterValidationError(
                "Unsupported operational report type."
            )
