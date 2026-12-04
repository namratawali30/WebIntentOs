from datetime import datetime, timezone
from uuid import uuid4

from app.core.intent_service import IntentService
from app.core.parameter_validator import WorkflowParameterValidator
from app.core.permission_manager import PermissionManager
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.intent import IntentParseRequest, IntentType
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.storage.workflow_store import WorkflowStore


class WorkflowService:
    """Manages workflow creation, approval and rejection."""

    def __init__(
        self,
        intent_service: IntentService,
        registry: WorkflowRegistry,
        permission_manager: PermissionManager,
        store: WorkflowStore,
    ) -> None:
        self.intent_service = intent_service
        self.registry = registry
        self.permission_manager = permission_manager
        self.store = store
        self.parameter_validator = WorkflowParameterValidator()

    def create_preview(
        self,
        request: IntentParseRequest,
        owner_id: str,
    ) -> WorkflowRecord:
        intent_result = self.intent_service.parse(request)

        if intent_result.intent == IntentType.UNSUPPORTED:
            raise ValueError(
                "The requested operation is not supported."
            )

        validated_parameters = self.parameter_validator.validate(
            intent_result.intent,
            intent_result.parameters,
        )

        validated_steps = self.registry.validate_steps(
            intent_result.steps
        )

        now = datetime.now(timezone.utc)

        workflow = WorkflowRecord(
            workflow_id=str(uuid4()),
            owner_id=owner_id,
            intent=intent_result.intent,
            description=intent_result.description,
            parameters=validated_parameters,
            steps=validated_steps,
            confidence=intent_result.confidence,
            status=WorkflowStatus.PENDING_APPROVAL,
            requires_user_approval=True,
            approval_message=(
                "Review the proposed actions before approving "
                "this workflow for execution."
            ),
            created_at=now,
            updated_at=now,
        )

        if not self.permission_manager.requires_approval(workflow):
            raise ValueError(
                "Workflow approval policy could not be enforced."
            )

        self.permission_manager.validate_workflow(workflow)
        self.store.save(workflow)

        return workflow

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

    def approve_workflow(
        self,
        workflow_id: str,
        owner_id: str,
    ) -> WorkflowRecord:
        workflow = self.get_workflow(workflow_id, owner_id)
        workflow = self.permission_manager.approve(workflow)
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
        )

        self.store.save(workflow)
        return workflow

    def get_history(
        self,
        owner_id: str,
        limit: int = 50,
    ) -> list[WorkflowRecord]:
        return self.store.list_by_owner(owner_id, limit)