from datetime import datetime, timedelta, timezone
import hashlib
import json
from typing import Any
from uuid import uuid4

from app.schemas.governance import ApprovalDecisionStatus, ApprovalRecord
from app.schemas.workflow import WorkflowRecord
from app.storage.platform_store import PlatformStore


DEFAULT_POLICY_VERSION = "v1"


def compute_workflow_payload_hash(
    workflow: WorkflowRecord,
    *,
    policy_version: str | None = None,
) -> str:
    """
    Compute canonical SHA-256 hash binding user, merchant, workflow, ordered actions,
    target resource, amount, currency, normalized parameters, and policy version.
    """
    version = policy_version or workflow.policy_version or DEFAULT_POLICY_VERSION
    params = workflow.parameters
    resource_id = (
        params.payment_id
        or params.transaction_id
        or params.order_id
        or params.refund_id
        or workflow.workflow_id
    )
    canonical_obj: dict[str, Any] = {
        "policy_version": version,
        "owner_id": workflow.owner_id,
        "merchant_account_id": workflow.merchant_account_id,
        "workflow_id": workflow.workflow_id,
        "intent": workflow.intent.value,
        "actions": [step.action for step in workflow.steps],
        "resource_id": resource_id,
        "amount_minor": params.amount_minor,
        "currency": params.currency,
        "parameters": params.model_dump(mode="json", exclude_none=True),
    }
    encoded = json.dumps(canonical_obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class ApprovalBinder:
    """Issues, verifies, and atomically consumes payload-hash-bound human approvals."""

    def __init__(self, store: PlatformStore) -> None:
        self.store = store

    def issue_approval(
        self,
        *,
        workflow: WorkflowRecord,
        approver_id: str,
        risk_level: str,
        ttl_minutes: int = 60,
        reason: str | None = None,
        policy_version: str = DEFAULT_POLICY_VERSION,
    ) -> ApprovalRecord:
        if not workflow.owner_id:
            raise ValueError("Workflow must have an owner_id before issuing approval binding.")

        now = datetime.now(timezone.utc)
        payload_hash = compute_workflow_payload_hash(workflow, policy_version=policy_version)
        primary_action = workflow.steps[-1].action if workflow.steps else None
        resource_id = (
            workflow.parameters.payment_id
            or workflow.parameters.transaction_id
            or workflow.parameters.order_id
            or workflow.parameters.refund_id
        )

        record = ApprovalRecord(
            approval_id=f"appr_{uuid4().hex[:16]}",
            workflow_id=workflow.workflow_id,
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            approver_id=approver_id,
            decision=ApprovalDecisionStatus.APPROVED,
            payload_hash=payload_hash,
            policy_version=policy_version,
            risk_level=risk_level,
            action_id=primary_action,
            resource_id=resource_id,
            amount_minor=workflow.parameters.amount_minor,
            currency=workflow.parameters.currency,
            reason=reason,
            expires_at=now + timedelta(minutes=max(1, ttl_minutes)),
            created_at=now,
        )
        self.store.save_approval(record)
        self.store.append_audit_event(
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            actor_id=approver_id,
            event_type="approval.granted",
            resource_type="workflow",
            resource_id=workflow.workflow_id,
            payload={
                "approval_id": record.approval_id,
                "payload_hash": payload_hash,
                "risk_level": risk_level,
                "action_id": primary_action,
                "target_resource_id": resource_id,
                "amount_minor": workflow.parameters.amount_minor,
                "currency": workflow.parameters.currency,
                "policy_version": policy_version,
            },
        )
        return record

    def verify_payload_binding(self, workflow: WorkflowRecord) -> ApprovalRecord:
        """Verify stored approval exists, is unexpired, and matches current canonical hash."""
        if not workflow.owner_id:
            raise ValueError("Workflow missing owner_id.")

        approval = self.store.get_latest_approval_for_workflow(
            workflow.workflow_id,
            workflow.owner_id,
        )
        if approval is None:
            raise PermissionError("No bound approval record found for workflow.")
        if approval.decision != ApprovalDecisionStatus.APPROVED:
            raise PermissionError(
                f"Approval record is not valid for execution (status: {approval.decision.value})."
            )

        expected_hash = compute_workflow_payload_hash(
            workflow,
            policy_version=approval.policy_version,
        )
        if approval.payload_hash != expected_hash:
            raise ValueError(
                "Approval payload hash mismatch: workflow parameters or actions changed after approval."
            )

        expires_utc = (
            approval.expires_at.replace(tzinfo=timezone.utc)
            if approval.expires_at.tzinfo is None
            else approval.expires_at.astimezone(timezone.utc)
        )
        if datetime.now(timezone.utc) > expires_utc:
            raise PermissionError("Bound approval has expired; re-approval is required.")

        return approval

    def consume_approval(
        self,
        *,
        workflow: WorkflowRecord,
        execution_id: str,
    ) -> ApprovalRecord:
        """Atomically consume the bound approval immediately prior to execution."""
        if not workflow.owner_id:
            raise ValueError("Workflow missing owner_id.")

        current_hash = compute_workflow_payload_hash(
            workflow,
            policy_version=workflow.policy_version or DEFAULT_POLICY_VERSION,
        )
        if workflow.approval_payload_hash and workflow.approval_payload_hash != current_hash:
            raise ValueError(
                "Approval payload hash mismatch on workflow record; parameters changed after approval."
            )

        approval = self.store.get_latest_approval_for_workflow(
            workflow.workflow_id,
            workflow.owner_id,
        )
        if approval is None:
            raise PermissionError("No bound approval record found for workflow.")

        consumed = self.store.consume_approval_atomically(
            approval_id=approval.approval_id,
            owner_id=workflow.owner_id,
            expected_payload_hash=current_hash,
            execution_id=execution_id,
        )
        self.store.append_audit_event(
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            actor_id=consumed.approver_id,
            event_type="approval.consumed",
            resource_type="execution",
            resource_id=execution_id,
            payload={
                "approval_id": consumed.approval_id,
                "workflow_id": workflow.workflow_id,
                "payload_hash": consumed.payload_hash,
            },
        )
        return consumed
