
from app.providers.base import IntentProvider
from app.schemas.intent import (
    IntentParseRequest,
    IntentParseResponse,
    IntentType,
)


ALLOWED_ACTIONS = {
    "filter_transactions",
    "retrieve_failure_reasons",
    "retrieve_transaction_details",
    "generate_payment_report",
    "filter_orders",
    "summarize_orders",
    "collect_operational_metrics",
    "generate_operational_report",
}


class IntentService:
    """Coordinates intent interpretation and action validation."""

    def __init__(self, provider: IntentProvider):
        self.provider = provider

    def parse(
        self,
        request: IntentParseRequest,
    ) -> IntentParseResponse:

        result = self.provider.parse(request)

        if result.intent == IntentType.UNSUPPORTED:
            return result

        for step in result.steps:
            if step.action not in ALLOWED_ACTIONS:
                raise ValueError(
                    f"Unsupported workflow action: {step.action}"
                )

        if not result.steps:
            raise ValueError(
                "Supported intents must contain at least one action."
            )

        return result
