import heapq

from pydantic import BaseModel, ConfigDict, Field

from app.intent.objective_model import ObjectiveCategory, StructuredObjective
from app.planning.action_graph import ACTION_NODES, ActionNode, PlannedStep


class PlannedWorkflow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: ObjectiveCategory
    target_provider: str
    goal_fact: str
    initial_facts: list[str] = Field(default_factory=list)
    steps: list[PlannedStep] = Field(default_factory=list)
    total_estimated_ms: int = 0
    total_risk_weight: int = 0
    paths_evaluated: int = 0
    requires_approval: bool = False
    optimization_summary: str


_GOAL_BY_OBJECTIVE: dict[tuple[ObjectiveCategory, str], str] = {
    (ObjectiveCategory.RAZORPAY_REFUND, "razorpay"): "razorpay_refund_created",
    (ObjectiveCategory.RAZORPAY_PAYMENT_CAPTURE, "razorpay"): "razorpay_payment_captured",
    (ObjectiveCategory.PAYMENT_INSPECT_SINGLE, "razorpay"): "razorpay_refund_balance_verified",
    (ObjectiveCategory.PAYMENT_INVESTIGATION, "razorpay"): "razorpay_payments_listed",
    (ObjectiveCategory.OPERATIONAL_REPORTING, "razorpay"): "operational_report_ready",
    (ObjectiveCategory.ORDER_MANAGEMENT, "razorpay"): "razorpay_orders_listed",
    (ObjectiveCategory.PAYMENT_INVESTIGATION, "mock_operations"): "operational_report_ready",
    (ObjectiveCategory.OPERATIONAL_REPORTING, "mock_operations"): "operational_report_ready",
    (ObjectiveCategory.ORDER_MANAGEMENT, "mock_operations"): "mock_orders_extracted",
    (ObjectiveCategory.FLAG_TRANSACTION_REVIEW, "mock_operations"): "mock_transaction_flagged",
}


class WorkflowOptimizer:
    """
    Computes the minimum-cost, capability-filtered valid action DAG
    reaching a target goal fact from current known application state.
    """

    def plan_shortest_valid_workflow(
        self,
        *,
        objective: StructuredObjective,
        enabled_capabilities: set[str],
        initial_facts: set[str] | None = None,
    ) -> PlannedWorkflow:
        if objective.objective == ObjectiveCategory.UNSUPPORTED:
            raise ValueError(
                objective.disallowed_reason or "Requested objective is outside permitted scope."
            )

        goal_key = (objective.objective, objective.target_provider)
        goal_fact = _GOAL_BY_OBJECTIVE.get(goal_key)
        if goal_fact is None:
            raise ValueError(
                f"No registered action path for objective '{objective.objective.value}' "
                f"on provider '{objective.target_provider}'."
            )

        known = frozenset(initial_facts or set())
        eligible_nodes = [
            node
            for node in ACTION_NODES.values()
            if node.provider == objective.target_provider
            and node.required_capability in enabled_capabilities
        ]

        # Dijkstra shortest path over reachable fact sets scored by (latency_ms, step_count, risk_weight)
        counter = 0
        pq: list[tuple[tuple[int, int, int], int, frozenset[str], tuple[ActionNode, ...]]] = [
            ((0, 0, 0), counter, known, ())
        ]
        best_cost: dict[frozenset[str], tuple[int, int, int]] = {known: (0, 0, 0)}
        evaluated = 0

        while pq:
            cost, _, facts, sequence = heapq.heappop(pq)
            evaluated += 1

            if goal_fact in facts:
                steps: list[PlannedStep] = []
                seen_facts = set(known)
                for node in sequence:
                    deps = [
                        prev.action_id
                        for prev in steps
                        if any(f in node.requires_facts for f in ACTION_NODES[prev.action_id].produces_facts)
                    ]
                    steps.append(
                        PlannedStep(
                            action_id=node.action_id,
                            provider=node.provider,
                            required_capability=node.required_capability,
                            description=node.description,
                            requires_approval=node.requires_approval,
                            risk_level=node.risk_level,
                            estimated_latency_ms=node.estimated_latency_ms,
                            depends_on=deps,
                            rationale=(
                                f"Required to achieve '{goal_fact}' "
                                f"(preconditions: {node.requires_facts or ['none']}; "
                                f"already known: {sorted(seen_facts & set(node.requires_facts)) or ['none']})."
                            ),
                        )
                    )
                    seen_facts.update(node.produces_facts)

                return PlannedWorkflow(
                    objective=objective.objective,
                    target_provider=objective.target_provider,
                    goal_fact=goal_fact,
                    initial_facts=sorted(known),
                    steps=steps,
                    total_estimated_ms=cost[0],
                    total_risk_weight=cost[2],
                    paths_evaluated=evaluated,
                    requires_approval=any(s.requires_approval for s in steps),
                    optimization_summary=(
                        f"Selected shortest valid {len(steps)}-step plan "
                        f"({cost[0]}ms est.) across {evaluated} state transitions."
                    ),
                )

            if cost > best_cost.get(facts, cost):
                continue

            for node in eligible_nodes:
                if all(req in facts for req in node.requires_facts):
                    next_facts = facts | frozenset(node.produces_facts)
                    if next_facts == facts:
                        continue
                    next_cost = (
                        cost[0] + node.estimated_latency_ms,
                        cost[1] + 1,
                        cost[2] + node.risk_weight,
                    )
                    if next_facts not in best_cost or next_cost < best_cost[next_facts]:
                        best_cost[next_facts] = next_cost
                        counter += 1
                        heapq.heappush(
                            pq,
                            (next_cost, counter, next_facts, sequence + (node,)),
                        )

        raise PermissionError(
            f"Cannot construct valid workflow for '{objective.objective.value}' on "
            f"'{objective.target_provider}': required capabilities are not enabled on this merchant account."
        )
