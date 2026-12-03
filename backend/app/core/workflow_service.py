
from datetime import datetime, timezone
from uuid import uuid4

from app.core.intent_service import IntentService
from app.core.permission_manager import PermissionManager
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.intent import (
    IntentParseRequest,
    IntentType,
)
from app.schemas.workflow import (
    WorkflowRecord,
    WorkflowStatus,
)
from app.storage.workflow_store import WorkflowStore


class WorkflowService:
    """Manages workflow creation, approval and rejection."""

    def __init__(
        self,
        intent_service: IntentService,
        registry: WorkflowRegistry,
        permission_manager: PermissionManager,
        store: WorkflowStore,
    ):

        self.intent_service = intent_service
        self.registry = registry
        self.permission_manager = permission_manager
        self.store = store

    def create_preview(
        self,
        request: IntentParseRequest,
    ) -> WorkflowRecord:

        # Step 1: Interpret the user's instruction.
        intent_result = self.intent_service.parse(request)

        if intent_result.intent == IntentType.UNSUPPORTED:
            raise ValueError(
                "The requested operation is not supported."
            )

        # Step 2: Validate actions against the registry.
        validated_steps = self.registry.validate_steps(
            intent_result.steps
        )

        # Step 3: Generate a workflow record.
        now = datetime.now(timezone.utc)

        workflow = WorkflowRecord(
            workflow_id=str(uuid4()),
            intent=intent_result.intent,
            description=intent_result.description,
            parameters=intent_result.parameters,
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

        # Step 4: Validate permissions.
        if not self.permission_manager.requires_approval(workflow):
            raise ValueError(
                "Workflow approval policy could not be enforced."
            )

        self.permission_manager.validate_workflow(workflow)

        # Step 5: Persist the workflow.
        self.store.save(workflow)

        return workflow

    def get_workflow(
        self,
        workflow_id: str,
    ) -> WorkflowRecord:

        workflow = self.store.get(workflow_id)

        if workflow is None:
            raise LookupError("Workflow not found.")

        return workflow

    def approve_workflow(
        self,
        workflow_id: str,
    ) -> WorkflowRecord:

        workflow = self.get_workflow(workflow_id)

        workflow = self.permission_manager.approve(workflow)

        self.store.save(workflow)

        return workflow

    def reject_workflow(
        self,
        workflow_id: str,
        reason: str | None = None,
    ) -> WorkflowRecord:

        workflow = self.get_workflow(workflow_id)

        workflow = self.permission_manager.reject(
            workflow,
            reason,
        )

        self.store.save(workflow)

        return workflow

    def get_history(
        self,
        limit: int = 50,
    ) -> list[WorkflowRecord]:

        return self.store.list_all(limit)
