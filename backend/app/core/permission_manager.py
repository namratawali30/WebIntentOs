from datetime import datetime, timedelta, timezone
import os

from app.registry.workflow_registry import RiskLevel, WorkflowRegistry
from app.schemas.intent import IntentType
from app.schemas.workflow import (
    WorkflowRecord,
    WorkflowStatus,
)


class PermissionManager:
    """Controls workflow approval, expiration, risk policy assessment, and execution eligibility."""

    DEFAULT_APPROVAL_TTL_MINUTES = 60

    def __init__(self, registry: WorkflowRegistry):
        self.registry = registry

    @classmethod
    def get_approval_ttl_minutes(cls) -> int:
        raw = os.getenv(
            "WEBINTENTOS_APPROVAL_TTL_MINUTES",
            str(cls.DEFAULT_APPROVAL_TTL_MINUTES),
        )
        try:
            minutes = int(raw)
        except ValueError:
            return cls.DEFAULT_APPROVAL_TTL_MINUTES
        return max(1, min(1440, minutes))

    def requires_approval(
        self,
        workflow: WorkflowRecord,
    ) -> bool:
        return True

    def assess_risk(self, workflow: WorkflowRecord) -> str:
        return self.registry.highest_risk_level(workflow.steps)

    def validate_workflow(
        self,
        workflow: WorkflowRecord,
    ) -> None:
        if workflow.intent == IntentType.UNSUPPORTED:
            raise ValueError(
                "Unsupported workflows cannot be executed."
            )

        if not workflow.requires_user_approval:
            raise ValueError(
                "Workflow must require explicit user approval."
            )

        if not workflow.steps:
            raise ValueError(
                "Workflow contains no executable actions."
            )

        for step in workflow.steps:
            action = self.registry.get_action(step.action)
            if action.risk_level == RiskLevel.RESTRICTED.value:
                raise ValueError(
                    f"Action '{action.name}' is restricted under current execution policy."
                )

    def approve(
        self,
        workflow: WorkflowRecord,
        actor_id: str | None = None,
    ) -> WorkflowRecord:
        if workflow.status != WorkflowStatus.PENDING_APPROVAL:
            raise ValueError(
                "Only pending workflows can be approved."
            )

        self.validate_workflow(workflow)

        now = datetime.now(timezone.utc)
        workflow.status = WorkflowStatus.APPROVED
        workflow.approved_by = actor_id or workflow.owner_id
        workflow.approved_at = now
        workflow.updated_at = now

        return workflow

    def reject(
        self,
        workflow: WorkflowRecord,
        reason: str | None = None,
        actor_id: str | None = None,
    ) -> WorkflowRecord:
        if workflow.status != WorkflowStatus.PENDING_APPROVAL:
            raise ValueError(
                "Only pending workflows can be rejected."
            )

        now = datetime.now(timezone.utc)
        workflow.status = WorkflowStatus.REJECTED
        workflow.rejection_reason = reason
        workflow.rejected_by = actor_id or workflow.owner_id
        workflow.rejected_at = now
        workflow.updated_at = now

        return workflow

    def is_approval_expired(self, workflow: WorkflowRecord) -> bool:
        if workflow.approved_at is None:
            return False

        approved_at = (
            workflow.approved_at.replace(tzinfo=timezone.utc)
            if workflow.approved_at.tzinfo is None
            else workflow.approved_at.astimezone(timezone.utc)
        )
        ttl = timedelta(minutes=self.get_approval_ttl_minutes())
        return datetime.now(timezone.utc) > (approved_at + ttl)

    def can_execute(
        self,
        workflow: WorkflowRecord,
    ) -> bool:
        if workflow.status != WorkflowStatus.APPROVED:
            return False

        if self.is_approval_expired(workflow):
            return False

        try:
            self.validate_workflow(workflow)
        except ValueError:
            return False

        return True
