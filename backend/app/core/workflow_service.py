from datetime import datetime, timezone
from typing import Any, Protocol
from uuid import uuid4

from app.core.exception_manager import (
    ClarificationRequiredError,
    ExceptionClassifier,
)
from app.core.intent_service import IntentService
from app.core.parameter_validator import WorkflowParameterValidator
from app.core.permission_manager import PermissionManager
from app.core.workflow_explainer import WorkflowExplainer
from app.intent.objective_model import ObjectiveCategory
from app.planning.planner_service import DynamicPlanResponse
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.intent import (
    IntentParameters,
    IntentParseRequest,
    IntentType,
    WorkflowStep,
)
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.security.approval_binder import ApprovalBinder, compute_workflow_payload_hash
from app.security.policy_engine import FinancialPolicyEngine
from app.storage.platform_store import PlatformStore


class WorkflowStore(Protocol):
    """Storage interface required by WorkflowService."""

    def save(self, workflow: WorkflowRecord) -> None:
        ...

    def get_owned(
        self,
        workflow_id: str,
        owner_id: str,
    ) -> WorkflowRecord | None:
        ...

    def list_by_owner(
        self,
        owner_id: str,
        limit: int,
    ) -> list[WorkflowRecord]:
        ...


class WorkflowService:
    """Manages workflow creation, explanation, policy evaluation, payload-bound approval, and rejection."""

    def __init__(
        self,
        intent_service: IntentService,
        registry: WorkflowRegistry,
        permission_manager: PermissionManager,
        store: WorkflowStore,
        platform_store: PlatformStore | None = None,
        user_store: Any | None = None,
    ) -> None:
        self.intent_service = intent_service
        self.registry = registry
        self.permission_manager = permission_manager
        self.store = store
        self.platform_store = platform_store
        self.user_store = user_store
        self.parameter_validator = WorkflowParameterValidator()
        self.explainer = WorkflowExplainer(registry=registry)
        self.approval_binder = ApprovalBinder(platform_store) if platform_store else None
        self.policy_engine = (
            FinancialPolicyEngine(registry=registry, store=platform_store)
            if platform_store
            else None
        )

    def create_preview(
        self,
        request: IntentParseRequest,
        owner_id: str,
    ) -> WorkflowRecord:
        try:
            intent_result = self.intent_service.parse(request)
        except ValueError as exc:
            message = str(exc)
            if (
                "4-digit year" in message
                or "Both start and end dates are required" in message
            ):
                raise ClarificationRequiredError(
                    exception_type="ambiguous_date",
                    message=message,
                    clarification_questions=[
                        "Please select or provide a complete date range."
                    ],
                    suggested_options=ExceptionClassifier.DEFAULT_DATE_OPTIONS,
                    original_prompt=request.prompt,
                ) from exc
            raise

        if intent_result.intent == IntentType.UNSUPPORTED:
            raise ValueError(intent_result.description)

        has_dates = (
            intent_result.parameters.date_from is not None
            and intent_result.parameters.date_to is not None
        )
        has_entity_target = (
            intent_result.parameters.customer is not None
            or intent_result.parameters.transaction_id is not None
        )

        if not has_dates and not has_entity_target:
            raise ExceptionClassifier.missing_date_range(request.prompt)

        return self.create_structured_workflow(
            owner_id=owner_id,
            intent=intent_result.intent,
            description=intent_result.description,
            parameters=intent_result.parameters,
            steps=intent_result.steps,
            confidence=intent_result.confidence,
            original_prompt=request.prompt,
        )

    def create_structured_workflow(
        self,
        owner_id: str,
        intent: IntentType,
        description: str,
        parameters: IntentParameters,
        steps: list[WorkflowStep],
        confidence: float = 1.0,
        original_prompt: str | None = None,
        merchant_account_id: str | None = None,
        authorized_approver_ids: list[str] | None = None,
    ) -> WorkflowRecord:
        validated_parameters = self.parameter_validator.validate(
            intent,
            parameters,
        )

        validated_steps = self.registry.validate_steps(steps)
        explanation = self.explainer.build_explanation(
            intent=intent,
            parameters=validated_parameters,
            steps=validated_steps,
        )

        now = datetime.now(timezone.utc)

        workflow = WorkflowRecord(
            workflow_id=str(uuid4()),
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            original_prompt=original_prompt,
            intent=intent,
            description=description,
            parameters=validated_parameters,
            steps=validated_steps,
            confidence=confidence,
            status=WorkflowStatus.PENDING_APPROVAL,
            requires_user_approval=True,
            approval_message=(
                f"Risk tier: {explanation.risk_level.replace('_', ' ')}. "
                "Review the proposed actions and parameters before approving execution."
            ),
            authorized_approver_ids=list(authorized_approver_ids or []),
            explanation=explanation,
            created_at=now,
            updated_at=now,
        )
        workflow.approval_payload_hash = compute_workflow_payload_hash(workflow)

        if not self.permission_manager.requires_approval(workflow):
            raise ValueError(
                "Workflow approval policy could not be enforced."
            )

        self.permission_manager.validate_workflow(workflow)
        self.store.save(workflow)

        return workflow

    def create_from_dynamic_plan(
        self,
        *,
        owner_id: str,
        prompt: str,
        merchant_account_id: str | None,
        plan_response: DynamicPlanResponse,
        authorized_approver_ids: list[str] | None = None,
    ) -> WorkflowRecord:
        obj = plan_response.objective
        if obj.objective == ObjectiveCategory.ORDER_MANAGEMENT:
            intent_type = IntentType.ORDER_MANAGEMENT
        elif obj.objective == ObjectiveCategory.OPERATIONAL_REPORTING:
            intent_type = IntentType.OPERATIONAL_REPORTING
        else:
            intent_type = IntentType.PAYMENT_INVESTIGATION

        entities = obj.entities
        params = IntentParameters(
            status=entities.status,
            order_status=entities.order_status,
            payment_status=entities.payment_status,
            customer=entities.customer,
            transaction_id=entities.transaction_id,
            review_note=entities.review_note,
            date_from=entities.date_from,
            date_to=entities.date_to,
            payment_id=entities.payment_id,
            refund_id=entities.refund_id,
            order_id=entities.order_id,
            amount_minor=entities.amount_minor,
            currency=entities.currency,
            target_provider=obj.target_provider,
        )
        steps = [
            WorkflowStep(
                action=step.action_id,
                description=step.description,
                requires_approval=step.requires_approval,
            )
            for step in plan_response.plan.steps
        ]
        return self.create_structured_workflow(
            owner_id=owner_id,
            intent=intent_type,
            description=plan_response.plan.optimization_summary,
            parameters=params,
            steps=steps,
            confidence=obj.confidence,
            original_prompt=prompt,
            merchant_account_id=merchant_account_id,
            authorized_approver_ids=authorized_approver_ids,
        )

    def get_workflow(
        self,
        workflow_id: str,
        owner_id: str,
    ) -> WorkflowRecord:
        workflow = self.store.get_owned(
            workflow_id,
            owner_id,
        )

        if workflow is None:
            raise LookupError("Workflow not found.")

        return workflow

    def _get_workflow_for_actor(
        self,
        workflow_id: str,
        actor_id: str,
    ) -> WorkflowRecord:
        if hasattr(self.store, "get_for_actor"):
            workflow = self.store.get_for_actor(workflow_id, actor_id)
        else:
            workflow = self.store.get_owned(workflow_id, actor_id)
        if workflow is None:
            raise LookupError("Workflow not found.")
        return workflow

    def authorize_approver(
        self,
        *,
        workflow_id: str,
        owner_id: str,
        approver_id: str,
    ) -> WorkflowRecord:
        workflow = self.get_workflow(workflow_id, owner_id)
        if approver_id not in workflow.authorized_approver_ids:
            workflow.authorized_approver_ids.append(approver_id)
            workflow.updated_at = datetime.now(timezone.utc)
            self.store.save(workflow)
        return workflow

    def approve_workflow(
        self,
        workflow_id: str,
        actor_id: str,
        *,
        expected_payload_hash: str | None = None,
        step_up_password: str | None = None,
        reason: str | None = None,
    ) -> WorkflowRecord:
        workflow = self._get_workflow_for_actor(workflow_id, actor_id)
        current_hash = compute_workflow_payload_hash(workflow)

        if expected_payload_hash is not None and expected_payload_hash.strip().lower() != current_hash:
            raise ValueError(
                "Approval payload hash mismatch; review the updated workflow parameters before approving."
            )

        if self.policy_engine is not None:
            approver_hash: str | None = None
            if step_up_password:
                from app.core import auth_dependencies as _auth_deps

                resolved_user_store = self.user_store or _auth_deps.user_store
                if resolved_user_store is not None:
                    user_row = resolved_user_store.get_by_id(actor_id)
                    if user_row is not None:
                        approver_hash = user_row.get("password_hash")
            self.policy_engine.evaluate_approval_request(
                workflow=workflow,
                approver_id=actor_id,
                step_up_password=step_up_password,
                approver_password_hash=approver_hash,
            )

        workflow = self.permission_manager.approve(workflow, actor_id=actor_id)
        workflow.approval_payload_hash = current_hash

        if self.approval_binder is not None:
            ttl = self.permission_manager.get_approval_ttl_minutes()
            risk = self.permission_manager.assess_risk(workflow)
            bound = self.approval_binder.issue_approval(
                workflow=workflow,
                approver_id=actor_id,
                risk_level=risk,
                ttl_minutes=ttl,
                reason=reason,
            )
            workflow.approval_id = bound.approval_id
            workflow.approval_payload_hash = bound.payload_hash

        self.store.save(workflow)
        return workflow

    def reject_workflow(
        self,
        workflow_id: str,
        owner_id: str,
        reason: str | None = None,
    ) -> WorkflowRecord:
        workflow = self.get_workflow(workflow_id, owner_id)

        workflow = self.permission_manager.reject(
            workflow,
            reason,
            actor_id=owner_id,
        )

        self.store.save(workflow)
        return workflow

    def get_history(
        self,
        owner_id: str,
        limit: int = 50,
    ) -> list[WorkflowRecord]:
        return self.store.list_by_owner(owner_id, limit)
