from dataclasses import dataclass
from enum import Enum

from app.schemas.intent import WorkflowStep


class RiskLevel(str, Enum):
    READ_ONLY = "read_only"
    LOW_RISK = "low_risk"
    HIGH_IMPACT = "high_impact"
    CRITICAL = "critical"
    RESTRICTED = "restricted"


@dataclass(frozen=True)
class WorkflowAction:
    name: str
    description: str
    category: str
    risk_level: str
    requires_approval: bool
    policy_note: str = "Registered read-only operational capability."


class WorkflowRegistry:
    """
    Central allowlist of supported workflow actions.

    The registry is the authority for which operations
    WebIntentOS is allowed to prepare and execute.
    """

    RISK_ORDER = {
        RiskLevel.READ_ONLY.value: 1,
        RiskLevel.LOW_RISK.value: 2,
        RiskLevel.HIGH_IMPACT.value: 3,
        RiskLevel.CRITICAL.value: 4,
        RiskLevel.RESTRICTED.value: 5,
    }

    def __init__(self):
        self._actions: dict[str, WorkflowAction] = {
            "filter_transactions": WorkflowAction(
                name="filter_transactions",
                description="Retrieve matching payment transactions.",
                category="payment",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only DOM filter and table inspection on transactions.",
            ),
            "retrieve_failure_reasons": WorkflowAction(
                name="retrieve_failure_reasons",
                description="Retrieve transaction failure details.",
                category="payment",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only inspection of failure reasons for failed transactions.",
            ),
            "retrieve_transaction_details": WorkflowAction(
                name="retrieve_transaction_details",
                description="Retrieve transaction details.",
                category="payment",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only inspection of matching transaction records.",
            ),
            "generate_payment_report": WorkflowAction(
                name="generate_payment_report",
                description="Generate a payment summary report.",
                category="reporting",
                risk_level=RiskLevel.LOW_RISK.value,
                requires_approval=True,
                policy_note="Aggregates filtered payment amounts and status counts into an audit report.",
            ),
            "filter_orders": WorkflowAction(
                name="filter_orders",
                description="Retrieve matching orders.",
                category="order",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only DOM filter and table inspection on orders.",
            ),
            "summarize_orders": WorkflowAction(
                name="summarize_orders",
                description="Summarize matching orders.",
                category="reporting",
                risk_level=RiskLevel.LOW_RISK.value,
                requires_approval=True,
                policy_note="Aggregates filtered order totals and fulfilment status counts.",
            ),
            "collect_operational_metrics": WorkflowAction(
                name="collect_operational_metrics",
                description="Collect operational metrics.",
                category="reporting",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only cross-table metric collection across transactions and orders.",
            ),
            "generate_operational_report": WorkflowAction(
                name="generate_operational_report",
                description="Generate an operational report.",
                category="reporting",
                risk_level=RiskLevel.LOW_RISK.value,
                requires_approval=True,
                policy_note="Compiles verified operational metrics from filtered records.",
            ),
            "flag_transaction_for_review": WorkflowAction(
                name="flag_transaction_for_review",
                description="Flag a transaction for compliance review.",
                category="payment",
                risk_level=RiskLevel.HIGH_IMPACT.value,
                requires_approval=True,
                policy_note="Controlled non-financial write action: attaches persistent review flag and verifies DOM state.",
            ),
            "open_dashboard": WorkflowAction(
                name="open_dashboard",
                description="Open operational dashboard in controlled browser.",
                category="navigation",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only navigation to allowlisted operations portal.",
            ),
            "extract_transactions": WorkflowAction(
                name="extract_transactions",
                description="Extract matching transaction rows from DOM.",
                category="payment",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only DOM extraction from transactions table.",
            ),
            "generate_report": WorkflowAction(
                name="generate_report",
                description="Compile operational summary report.",
                category="reporting",
                risk_level=RiskLevel.LOW_RISK.value,
                requires_approval=True,
                policy_note="Compiles structured summary from extracted operational records.",
            ),
            "extract_orders": WorkflowAction(
                name="extract_orders",
                description="Extract matching order rows from DOM.",
                category="order",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only DOM extraction from orders table.",
            ),
            "razorpay_list_payments": WorkflowAction(
                name="razorpay_list_payments",
                description="Fetch live payments from Razorpay API.",
                category="razorpay_read",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only HTTPS GET query against merchant Razorpay payments.",
            ),
            "razorpay_fetch_payment": WorkflowAction(
                name="razorpay_fetch_payment",
                description="Fetch Razorpay payment details and capture state.",
                category="razorpay_read",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only HTTPS GET inspection of target payment.",
            ),
            "razorpay_list_payment_refunds": WorkflowAction(
                name="razorpay_list_payment_refunds",
                description="Inspect refunds and refundable balance for a Razorpay payment.",
                category="razorpay_read",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only refund ledger check prior to any money movement.",
            ),
            "razorpay_list_orders": WorkflowAction(
                name="razorpay_list_orders",
                description="Fetch live orders from Razorpay API.",
                category="razorpay_read",
                risk_level=RiskLevel.READ_ONLY.value,
                requires_approval=False,
                policy_note="Read-only HTTPS GET query against merchant Razorpay orders.",
            ),
            "razorpay_generate_report": WorkflowAction(
                name="razorpay_generate_report",
                description="Generate operational summary from Razorpay records.",
                category="reporting",
                risk_level=RiskLevel.LOW_RISK.value,
                requires_approval=True,
                policy_note="Compiles operational analytics report from live Razorpay data.",
            ),
            "razorpay_create_refund": WorkflowAction(
                name="razorpay_create_refund",
                description="Initiate an idempotent Razorpay refund.",
                category="razorpay_write",
                risk_level=RiskLevel.CRITICAL.value,
                requires_approval=True,
                policy_note="Critical financial mutation requiring payload-hash approval binding and pre-write balance verification.",
            ),
            "razorpay_capture_payment": WorkflowAction(
                name="razorpay_capture_payment",
                description="Capture an authorized Razorpay payment.",
                category="razorpay_write",
                risk_level=RiskLevel.CRITICAL.value,
                requires_approval=True,
                policy_note="Critical financial mutation requiring payload-hash approval binding and authorization status check.",
            ),
        }

    def get_action(self, action_name: str) -> WorkflowAction:
        action = self._actions.get(action_name)

        if action is None:
            raise ValueError(
                f"Action '{action_name}' is not registered."
            )

        return action

    def is_registered(self, action_name: str) -> bool:
        return action_name in self._actions

    def get_all_actions(self) -> list[WorkflowAction]:
        return list(self._actions.values())

    def highest_risk_level(self, steps: list[WorkflowStep]) -> str:
        highest = RiskLevel.READ_ONLY.value
        highest_rank = self.RISK_ORDER[highest]

        for step in steps:
            action = self.get_action(step.action)
            rank = self.RISK_ORDER.get(action.risk_level, 4)
            if rank > highest_rank:
                highest = action.risk_level
                highest_rank = rank

        return highest

    def validate_steps(
        self,
        steps: list[WorkflowStep],
    ) -> list[WorkflowStep]:
        """
        Validate all steps and derive their approval requirements
        from trusted registry metadata.
        """
        if not steps:
            raise ValueError(
                "A workflow must contain at least one action."
            )

        if len(steps) > 10:
            raise ValueError(
                "A workflow cannot contain more than 10 actions."
            )

        validated_steps = []

        for step in steps:
            action = self.get_action(step.action)

            validated_steps.append(
                WorkflowStep(
                    action=action.name,
                    description=action.description,
                    requires_approval=action.requires_approval,
                )
            )

        return validated_steps
