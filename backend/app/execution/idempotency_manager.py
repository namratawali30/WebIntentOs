from datetime import datetime, timezone
from typing import Any

from app.schemas.governance import IdempotencyRecord, IdempotencyStatus
from app.schemas.workflow import WorkflowRecord
from app.security.approval_binder import compute_workflow_payload_hash
from app.storage.platform_store import PlatformStore


class IdempotencyManager:
    """Manages persistent idempotency locks for external state-changing API mutations."""

    def __init__(self, store: PlatformStore) -> None:
        self.store = store

    @staticmethod
    def build_key(workflow_id: str, action_id: str) -> str:
        """Deterministic key per workflow + action preventing duplicate provider writes."""
        return f"idem_{workflow_id[:48]}_{action_id[:48]}"

    def reserve_for_action(
        self,
        *,
        workflow: WorkflowRecord,
        execution_id: str,
        action_id: str,
    ) -> IdempotencyRecord:
        if not workflow.owner_id:
            raise ValueError("Workflow owner_id is required for idempotency reservation.")

        now = datetime.now(timezone.utc)
        key = self.build_key(workflow.workflow_id, action_id)
        payload_hash = workflow.approval_payload_hash or compute_workflow_payload_hash(workflow)

        record = IdempotencyRecord(
            idempotency_key=key,
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            workflow_id=workflow.workflow_id,
            execution_id=execution_id,
            action_id=action_id,
            payload_hash=payload_hash,
            status=IdempotencyStatus.IN_PROGRESS,
            created_at=now,
            updated_at=now,
        )
        reserved = self.store.reserve_idempotency(record)
        self.store.append_audit_event(
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            actor_id=workflow.owner_id,
            event_type="execution.critical_write_started",
            resource_type="idempotency",
            resource_id=key,
            payload={
                "workflow_id": workflow.workflow_id,
                "execution_id": execution_id,
                "action_id": action_id,
                "payload_hash": payload_hash,
            },
        )
        return reserved

    def mark_succeeded(
        self,
        *,
        idempotency_key: str,
        provider_reference_id: str | None = None,
        response_summary: dict[str, Any] | None = None,
    ) -> IdempotencyRecord:
        return self.store.update_idempotency_status(
            idempotency_key=idempotency_key,
            status=IdempotencyStatus.SUCCEEDED,
            provider_reference_id=provider_reference_id,
            response_summary=response_summary or {},
        )

    def mark_failed(
        self,
        *,
        idempotency_key: str,
        reason: str,
    ) -> IdempotencyRecord:
        return self.store.update_idempotency_status(
            idempotency_key=idempotency_key,
            status=IdempotencyStatus.FAILED,
            response_summary={"error": reason[:300]},
        )

    def mark_requires_reconciliation(
        self,
        *,
        idempotency_key: str,
        reason: str,
    ) -> IdempotencyRecord:
        return self.store.update_idempotency_status(
            idempotency_key=idempotency_key,
            status=IdempotencyStatus.REQUIRES_RECONCILIATION,
            response_summary={"reason": reason[:300]},
        )
