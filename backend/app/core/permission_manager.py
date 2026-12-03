
from datetime import datetime, timezone

from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.workflow import (
    WorkflowRecord,
    WorkflowStatus,
)


class PermissionManager:
    """Controls workflow approval and execution eligibility."""

    def __init__(self, registry: WorkflowRegistry):
        self.registry = registry

    def requires_approval(
        self,
        workflow: WorkflowRecord,
    ) -> bool:
        return True

    def validate_workflow(
        self,
        workflow: WorkflowRecord,
    ) -> None:

        if not workflow.steps:
            raise ValueError(
                "Workflow contains no executable actions."
            )

        for step in workflow.steps:
            self.registry.get_action(step.action)

    def approve(
        self,
        workflow: WorkflowRecord,
    ) -> WorkflowRecord:

        if workflow.status != WorkflowStatus.PENDING_APPROVAL:
            raise ValueError(
                "Only pending workflows can be approved."
            )

        self.validate_workflow(workflow)

        workflow.status = WorkflowStatus.APPROVED
        workflow.updated_at = datetime.now(timezone.utc)

        return workflow

    def reject(
        self,
        workflow: WorkflowRecord,
        reason: str | None = None,
    ) -> WorkflowRecord:

        if workflow.status != WorkflowStatus.PENDING_APPROVAL:
            raise ValueError(
                "Only pending workflows can be rejected."
            )

        workflow.status = WorkflowStatus.REJECTED
        workflow.rejection_reason = reason
        workflow.updated_at = datetime.now(timezone.utc)

        return workflow

    def can_execute(
        self,
        workflow: WorkflowRecord,
    ) -> bool:

        if workflow.status != WorkflowStatus.APPROVED:
            return False

        try:
            self.validate_workflow(workflow)
        except ValueError:
            return False

        return True
