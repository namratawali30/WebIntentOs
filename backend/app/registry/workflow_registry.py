
from dataclasses import dataclass

from app.schemas.intent import WorkflowStep


@dataclass(frozen=True)
class WorkflowAction:
    name: str
    description: str
    category: str
    risk_level: str
    requires_approval: bool


class WorkflowRegistry:
    """
    Central allowlist of supported workflow actions.

    The registry is the authority for which operations
    WebIntentOS is allowed to prepare.
    """

    def __init__(self):

        self._actions: dict[str, WorkflowAction] = {
            "filter_transactions": WorkflowAction(
                name="filter_transactions",
                description="Retrieve matching payment transactions.",
                category="payment",
                risk_level="low",
                requires_approval=False,
            ),

            "retrieve_failure_reasons": WorkflowAction(
                name="retrieve_failure_reasons",
                description="Retrieve transaction failure details.",
                category="payment",
                risk_level="low",
                requires_approval=False,
            ),

            "retrieve_transaction_details": WorkflowAction(
                name="retrieve_transaction_details",
                description="Retrieve transaction details.",
                category="payment",
                risk_level="low",
                requires_approval=False,
            ),

            "generate_payment_report": WorkflowAction(
                name="generate_payment_report",
                description="Generate a payment summary report.",
                category="reporting",
                risk_level="low",
                requires_approval=False,
            ),

            "filter_orders": WorkflowAction(
                name="filter_orders",
                description="Retrieve matching orders.",
                category="order",
                risk_level="low",
                requires_approval=False,
            ),

            "summarize_orders": WorkflowAction(
                name="summarize_orders",
                description="Summarize matching orders.",
                category="reporting",
                risk_level="low",
                requires_approval=False,
            ),

            "collect_operational_metrics": WorkflowAction(
                name="collect_operational_metrics",
                description="Collect operational metrics.",
                category="reporting",
                risk_level="low",
                requires_approval=False,
            ),

            "generate_operational_report": WorkflowAction(
                name="generate_operational_report",
                description="Generate an operational report.",
                category="reporting",
                risk_level="low",
                requires_approval=False,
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
