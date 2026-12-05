from collections import defaultdict, deque

from app.discovery.state_inspector import PaymentEligibilityReport
from app.intent.objective_model import ObjectiveCategory, StructuredObjective
from app.planning.action_graph import ACTION_NODES
from app.planning.workflow_optimizer import PlannedWorkflow


class PlanValidationError(ValueError):
    """Raised when a planned action DAG violates capability, dependency, cycle, or state rules."""


class PlanValidator:
    """Validates capability availability, acyclic dependencies, preconditions, and live eligibility."""

    def validate(
        self,
        *,
        plan: PlannedWorkflow,
        objective: StructuredObjective,
        enabled_capabilities: set[str],
        payment_eligibility: PaymentEligibilityReport | None = None,
    ) -> None:
        if not plan.steps:
            raise PlanValidationError("Planned workflow contains zero executable steps.")

        step_ids = [s.action_id for s in plan.steps]
        if len(step_ids) != len(set(step_ids)):
            raise PlanValidationError("Planned workflow contains duplicate action nodes.")

        # 1. Acyclicity check via topological Kahn ordering
        indegree: dict[str, int] = {sid: 0 for sid in step_ids}
        adjacency: dict[str, list[str]] = defaultdict(list)
        step_set = set(step_ids)

        for step in plan.steps:
            for dep in step.depends_on:
                if dep not in step_set:
                    raise PlanValidationError(f"Step '{step.action_id}' depends on missing step '{dep}'.")
                adjacency[dep].append(step.action_id)
                indegree[step.action_id] += 1

        queue = deque(sid for sid, deg in indegree.items() if deg == 0)
        visited = 0
        while queue:
            current = queue.popleft()
            visited += 1
            for nxt in adjacency[current]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)
        if visited != len(step_ids):
            raise PlanValidationError("Planned workflow action graph contains a dependency cycle.")

        # 2. Capability & precondition satisfaction check
        facts = set(plan.initial_facts)
        for step in plan.steps:
            node = ACTION_NODES.get(step.action_id)
            if node is None:
                raise PlanValidationError(f"Unregistered planned action '{step.action_id}'.")
            if node.required_capability not in enabled_capabilities:
                raise PlanValidationError(
                    f"Capability '{node.required_capability}' is disabled for action '{step.action_id}'."
                )
            missing_facts = [req for req in node.requires_facts if req not in facts]
            if missing_facts:
                raise PlanValidationError(
                    f"Step '{step.action_id}' is missing required preconditions: {missing_facts}."
                )
            facts.update(node.produces_facts)

        # 3. Live financial pre-state eligibility checks
        if objective.objective == ObjectiveCategory.RAZORPAY_REFUND and payment_eligibility is not None:
            if not payment_eligibility.eligible_for_refund:
                raise PlanValidationError(
                    payment_eligibility.disqualification_reason
                    or "Target Razorpay payment is not eligible for refund."
                )

        if objective.objective == ObjectiveCategory.RAZORPAY_PAYMENT_CAPTURE and payment_eligibility is not None:
            if not payment_eligibility.eligible_for_capture:
                raise PlanValidationError(
                    f"Target payment status is '{payment_eligibility.status}' and cannot be captured."
                )
