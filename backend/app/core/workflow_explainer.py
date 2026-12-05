from app.registry.workflow_registry import RiskLevel, WorkflowRegistry
from app.schemas.intent import IntentParameters, IntentType, WorkflowStep
from app.schemas.workflow import (
    ActionExplanation,
    ParameterExplanation,
    WorkflowExplanation,
)


class WorkflowExplainer:
    """Builds transparent, deterministic explanations for proposed workflows."""

    INTENT_RATIONALES = {
        IntentType.PAYMENT_INVESTIGATION: (
            "Identified payment/transaction operational keywords and mapped the "
            "request to read-only payment investigation actions."
        ),
        IntentType.ORDER_MANAGEMENT: (
            "Identified order fulfilment keywords and mapped the request to "
            "order filtering and summary actions."
        ),
        IntentType.OPERATIONAL_REPORTING: (
            "Identified reporting/analytics keywords and mapped the request to "
            "cross-table operational metric collection and report compilation."
        ),
    }

    APPROVAL_POLICIES = {
        RiskLevel.READ_ONLY.value: (
            "Read-only inspection workflow. Explicit human review is still required "
            "before launching controlled browser automation."
        ),
        RiskLevel.LOW_RISK.value: (
            "Low-risk reporting workflow. Aggregates filtered operational records "
            "without modifying dashboard state; requires explicit human approval."
        ),
        RiskLevel.HIGH_IMPACT.value: (
            "High-impact workflow requiring heightened operator review and explicit approval."
        ),
        RiskLevel.CRITICAL.value: (
            "Critical financial workflow protected by canonical payload-hash binding, "
            "policy limits, step-up authentication, and pre-execution verification."
        ),
        RiskLevel.RESTRICTED.value: (
            "Restricted workflow requiring strict authorization."
        ),
    }

    def __init__(self, registry: WorkflowRegistry) -> None:
        self.registry = registry

    def build_explanation(
        self,
        intent: IntentType,
        parameters: IntentParameters,
        steps: list[WorkflowStep],
    ) -> WorkflowExplanation:
        extracted = self._explain_parameters(intent, parameters)
        actions = self._explain_actions(steps)
        overall_risk = self.registry.highest_risk_level(steps)

        summary = self._build_summary(intent, parameters)
        rationale = self.INTENT_RATIONALES.get(
            intent,
            "Mapped the request to registered operational actions.",
        )

        security_boundaries = [
            "Only allowlisted actions from WorkflowRegistry can execute.",
            "Browser navigation is locked to the trusted /mock-operations/ dashboard origin and path.",
            "Arbitrary JavaScript evaluation, file downloads, and financial mutations are blocked.",
            "Execution is atomically reserved to run at most once after explicit human approval.",
        ]

        failure_modes = [
            "No matching records in the selected date/status range (returns verified empty result set).",
            "Dashboard selector missing or unreachable (fails safely and cleans up browser context).",
            "Browser timeout (>10s) or unexpected redirect (aborts without automatic retry).",
        ]

        return WorkflowExplanation(
            understood_summary=summary,
            intent_rationale=rationale,
            extracted_parameters=extracted,
            action_rationales=actions,
            risk_level=overall_risk,
            approval_policy=self.APPROVAL_POLICIES.get(
                overall_risk,
                "Explicit human approval is required prior to execution.",
            ),
            security_boundaries=security_boundaries,
            potential_failure_modes=failure_modes,
        )

    @staticmethod
    def _build_summary(
        intent: IntentType,
        parameters: IntentParameters,
    ) -> str:
        if parameters.transaction_id:
            return (
                f"Flag transaction {parameters.transaction_id} for operational compliance review "
                "and verify the persisted flag in the dashboard DOM."
            )

        date_phrase = (
            f"from {parameters.date_from.isoformat()} to {parameters.date_to.isoformat()}"
            if parameters.date_from and parameters.date_to
            else "across all recorded dates"
        )
        customer_phrase = f" for customer {parameters.customer}" if parameters.customer else ""

        if intent == IntentType.PAYMENT_INVESTIGATION:
            status = parameters.payment_status or parameters.status or "all"
            return f"Inspect {status} payment transactions{customer_phrase} {date_phrase}."

        if intent == IntentType.ORDER_MANAGEMENT:
            status = parameters.order_status or "all"
            return f"Review {status} orders{customer_phrase} and compute fulfilment summary {date_phrase}."

        if intent == IntentType.OPERATIONAL_REPORTING:
            return f"Collect transaction and order metrics to generate an operational report {date_phrase}."

        return "Execute a controlled operational workflow."

    @staticmethod
    def _explain_parameters(
        intent: IntentType,
        parameters: IntentParameters,
    ) -> list[ParameterExplanation]:
        items: list[ParameterExplanation] = []

        if intent == IntentType.PAYMENT_INVESTIGATION:
            status = parameters.payment_status or parameters.status or "all"
            items.append(
                ParameterExplanation(
                    name="payment_status",
                    value=status,
                    source_reason=(
                        "Extracted payment status filter from your instruction."
                        if (parameters.payment_status or parameters.status)
                        else "Defaulted to 'all' because no specific status filter was requested."
                    ),
                )
            )

        if intent == IntentType.ORDER_MANAGEMENT:
            status = parameters.order_status or "all"
            items.append(
                ParameterExplanation(
                    name="order_status",
                    value=status,
                    source_reason=(
                        "Extracted order status filter from your instruction."
                        if parameters.order_status
                        else "Defaulted to 'all' because no specific order status was requested."
                    ),
                )
            )

        if parameters.customer:
            items.append(
                ParameterExplanation(
                    name="customer",
                    value=parameters.customer,
                    source_reason="Extracted target customer name filter from your instruction.",
                )
            )

        if parameters.transaction_id:
            items.append(
                ParameterExplanation(
                    name="transaction_id",
                    value=parameters.transaction_id,
                    source_reason="Extracted target transaction ID for review flagging.",
                )
            )

        if parameters.review_note:
            items.append(
                ParameterExplanation(
                    name="review_note",
                    value=parameters.review_note,
                    source_reason="Extracted compliance review note from your instruction.",
                )
            )

        if parameters.date_from and parameters.date_to:
            items.append(
                ParameterExplanation(
                    name="date_range",
                    value=f"{parameters.date_from.isoformat()} to {parameters.date_to.isoformat()}",
                    source_reason="Validated inclusive ISO date boundaries (Asia/Kolkata reference for relative dates).",
                )
            )

        if parameters.report_type:
            items.append(
                ParameterExplanation(
                    name="report_type",
                    value=parameters.report_type,
                    source_reason="Mapped reporting request to registered operational summary template.",
                )
            )

        return items

    def _explain_actions(
        self,
        steps: list[WorkflowStep],
    ) -> list[ActionExplanation]:
        explained: list[ActionExplanation] = []

        for step in steps:
            action = self.registry.get_action(step.action)
            explained.append(
                ActionExplanation(
                    action=action.name,
                    purpose=action.description,
                    risk_level=action.risk_level,
                    requires_approval=action.requires_approval,
                    policy_note=action.policy_note,
                )
            )

        return explained
