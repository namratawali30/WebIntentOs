from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.sanitization import sanitize_plain_text
from app.discovery.application_discovery import ApplicationDiscoveryService
from app.discovery.state_inspector import PaymentEligibilityReport
from app.intent.constraint_extractor import IntentEntityExtractor
from app.intent.objective_model import ObjectiveCategory, StructuredObjective
from app.planning.plan_validator import PlanValidator
from app.planning.workflow_optimizer import PlannedWorkflow, WorkflowOptimizer


class DynamicPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=5, max_length=2000)
    merchant_account_id: str | None = Field(default=None, min_length=3, max_length=128)
    refresh_capabilities: bool = False
    inspect_live_state: bool = True

    @field_validator("prompt")
    @classmethod
    def sanitize_prompt(cls, value: str) -> str:
        cleaned = sanitize_plain_text(value, allow_newlines=True)
        if len(cleaned) < 5:
            raise ValueError("Prompt must contain at least 5 characters.")
        return cleaned


class DynamicPlanResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: StructuredObjective
    plan: PlannedWorkflow
    payment_eligibility: PaymentEligibilityReport | None = None
    enabled_capabilities: list[str] = Field(default_factory=list)
    validation_passed: bool = True


class PlannerService:
    """
    Converts natural language objectives into validated shortest-path DAG plans
    grounded in live discovered merchant capabilities and resource state.
    """

    def __init__(
        self,
        *,
        discovery_service: ApplicationDiscoveryService,
        extractor: IntentEntityExtractor | None = None,
        optimizer: WorkflowOptimizer | None = None,
        validator: PlanValidator | None = None,
    ) -> None:
        self.discovery_service = discovery_service
        self.extractor = extractor or IntentEntityExtractor()
        self.optimizer = optimizer or WorkflowOptimizer()
        self.validator = validator or PlanValidator()

    def build_plan(
        self,
        *,
        owner_id: str,
        request: DynamicPlanRequest,
    ) -> DynamicPlanResponse:
        objective = self.extractor.extract(
            request.prompt,
            merchant_account_id=request.merchant_account_id,
        )
        if objective.objective == ObjectiveCategory.UNSUPPORTED:
            raise ValueError(
                objective.disallowed_reason or "Requested operation is not supported."
            )
        if objective.missing_fields:
            raise ValueError(
                "Additional context required before planning: "
                + ", ".join(objective.missing_fields)
            )

        summary = self.discovery_service.discover_context(
            owner_id=owner_id,
            merchant_account_id=request.merchant_account_id,
            payment_id=objective.entities.payment_id if request.inspect_live_state else None,
            requested_refund_minor=objective.entities.amount_minor,
            refresh_live=request.refresh_capabilities,
        )

        enabled_caps = {cap.capability_id for cap in summary.capability_snapshot.capabilities}

        # Populate already-verified live facts only for write objectives so read inspections still emit read steps
        initial_facts: set[str] = set()
        eligibility = summary.payment_eligibility
        if eligibility is not None and objective.requires_write:
            initial_facts.add("razorpay_payment_loaded")
            initial_facts.add("payment_capture_checked")
            initial_facts.add("razorpay_refund_balance_verified")

        plan = self.optimizer.plan_shortest_valid_workflow(
            objective=objective,
            enabled_capabilities=enabled_caps,
            initial_facts=initial_facts,
        )

        self.validator.validate(
            plan=plan,
            objective=objective,
            enabled_capabilities=enabled_caps,
            payment_eligibility=eligibility,
        )

        return DynamicPlanResponse(
            objective=objective,
            plan=plan,
            payment_eligibility=eligibility,
            enabled_capabilities=sorted(enabled_caps),
            validation_passed=True,
        )
