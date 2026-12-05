from datetime import datetime, timezone
from typing import Any, Callable
from uuid import uuid4

from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.schemas.execution import ExecutionStatus
from app.schemas.governance import (
    IdempotencyStatus,
    IntegrationProvider,
    ReconciliationRecord,
    ReconciliationStatus,
)
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.security.credential_vault import CredentialVaultService
from app.security.redaction import redact_text
from app.storage.execution_store import ExecutionStore
from app.storage.platform_store import PlatformStore
from app.storage.workflow_store import WorkflowStore


class ReconciliationService:
    """
    Opens, tracks, and reconciles uncertain-outcome financial mutations against
    live Razorpay provider state before allowing any retry or closure.
    """

    def __init__(
        self,
        *,
        platform_store: PlatformStore,
        vault_service: CredentialVaultService,
        execution_store: ExecutionStore | None = None,
        workflow_store: WorkflowStore | None = None,
        connector_factory: Callable[..., RazorpayConnector] | None = None,
    ) -> None:
        self.platform_store = platform_store
        self.vault_service = vault_service
        self.execution_store = execution_store
        self.workflow_store = workflow_store
        self._connector_factory = connector_factory or (lambda **kw: RazorpayConnector(**kw))

    def open_reconciliation(
        self,
        *,
        workflow: WorkflowRecord,
        execution_id: str,
        action_id: str,
        resource_id: str | None,
        idempotency_key: str | None,
        reason: str,
        provider_state: dict[str, Any] | None = None,
    ) -> ReconciliationRecord:
        if not workflow.owner_id:
            raise ValueError("Workflow owner_id is required to open reconciliation.")

        now = datetime.now(timezone.utc)
        rec = ReconciliationRecord(
            reconciliation_id=f"recon_{uuid4().hex[:16]}",
            execution_id=execution_id,
            workflow_id=workflow.workflow_id,
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            provider=IntegrationProvider.RAZORPAY,
            action_id=action_id,
            resource_id=resource_id,
            idempotency_key=idempotency_key,
            status=ReconciliationStatus.PENDING,
            reason=redact_text(reason)[:1000],
            provider_state=provider_state or {},
            created_at=now,
        )
        self.platform_store.save_reconciliation(rec)
        self.platform_store.append_audit_event(
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            actor_id=workflow.owner_id,
            event_type="execution.reconciliation_required",
            resource_type="reconciliation",
            resource_id=rec.reconciliation_id,
            payload={
                "execution_id": execution_id,
                "workflow_id": workflow.workflow_id,
                "action_id": action_id,
                "target_resource_id": resource_id,
                "idempotency_key": idempotency_key,
                "reason": rec.reason,
            },
        )
        return rec

    def _get_record_owned(self, reconciliation_id: str, owner_id: str) -> ReconciliationRecord:
        records = self.platform_store.list_reconciliations_by_owner(owner_id)
        for item in records:
            if item.reconciliation_id == reconciliation_id:
                return item
        raise LookupError("Reconciliation record not found for owner.")

    def reconcile_with_provider(
        self,
        *,
        reconciliation_id: str,
        owner_id: str,
        expected_amount_minor: int | None = None,
    ) -> ReconciliationRecord:
        """Query live Razorpay state to determine whether an uncertain write actually persisted."""
        rec = self._get_record_owned(reconciliation_id, owner_id)
        if rec.status != ReconciliationStatus.PENDING:
            return rec

        if not rec.merchant_account_id or not rec.resource_id:
            raise ValueError("Merchant account and resource_id are required for automatic reconciliation.")

        merchant, _, creds = self.vault_service.resolve_active_credentials(
            owner_id=owner_id,
            merchant_account_id=rec.merchant_account_id,
            provider=IntegrationProvider.RAZORPAY,
        )
        connector = self._connector_factory(
            key_id=str(creds["key_id"]),
            key_secret=str(creds["key_secret"]),
            environment_mode=merchant.environment_mode,
        )

        payment = connector.get_payment(rec.resource_id)
        now = datetime.now(timezone.utc)
        matched_ref: str | None = None
        provider_snapshot: dict[str, Any] = payment.model_dump()

        if rec.action_id == "razorpay_create_refund":
            refunds = connector.list_payment_refunds(rec.resource_id, count=50)
            provider_snapshot["refunds"] = [r.model_dump() for r in refunds]
            created_after = int(rec.created_at.timestamp()) - 300
            expected_receipt = f"wf_{rec.workflow_id[:24]}"
            for rfnd in refunds:
                receipt_matches = bool(
                    rfnd.receipt
                    and (
                        rfnd.receipt == expected_receipt
                        or rec.workflow_id in rfnd.receipt
                    )
                )
                amount_matches = (
                    expected_amount_minor is None
                    or rfnd.amount == expected_amount_minor
                )
                if receipt_matches or (amount_matches and rfnd.created_at >= created_after):
                    matched_ref = rfnd.id
                    break
            matched = matched_ref is not None
        elif rec.action_id == "razorpay_capture_payment":
            matched = payment.captured or payment.status == "captured"
            matched_ref = payment.id if matched else None
        else:
            matched = False

        rec.provider_state = provider_snapshot
        rec.resolved_at = now
        rec.resolved_by = owner_id
        rec.status = (
            ReconciliationStatus.MATCHED_SUCCEEDED
            if matched
            else ReconciliationStatus.MATCHED_FAILED
        )
        self.platform_store.save_reconciliation(rec)

        if rec.idempotency_key:
            self.platform_store.update_idempotency_status(
                idempotency_key=rec.idempotency_key,
                status=(
                    IdempotencyStatus.SUCCEEDED
                    if matched
                    else IdempotencyStatus.FAILED
                ),
                provider_reference_id=matched_ref,
                response_summary={"reconciled_status": rec.status.value},
            )

        self._sync_execution_and_workflow_status(
            rec=rec,
            owner_id=owner_id,
            matched=matched,
        )

        self.platform_store.append_audit_event(
            owner_id=owner_id,
            merchant_account_id=rec.merchant_account_id,
            actor_id=owner_id,
            event_type="execution.reconciled",
            resource_type="reconciliation",
            resource_id=rec.reconciliation_id,
            payload={
                "status": rec.status.value,
                "provider_reference_id": matched_ref,
            },
        )
        return rec

    def _sync_execution_and_workflow_status(
        self,
        *,
        rec: ReconciliationRecord,
        owner_id: str,
        matched: bool,
    ) -> None:
        if self.execution_store is not None:
            exec_rec = self.execution_store.get(rec.execution_id)
            if exec_rec is not None:
                exec_rec.status = (
                    ExecutionStatus.COMPLETED if matched else ExecutionStatus.FAILED
                )
                exec_rec.finished_at = datetime.now(timezone.utc)
                if matched:
                    exec_rec.error_message = None
                    exec_rec.exception_type = None
                self.execution_store.save(exec_rec)

        if self.workflow_store is not None:
            wf_rec = self.workflow_store.get_owned(rec.workflow_id, owner_id)
            if wf_rec is not None:
                wf_rec.status = (
                    WorkflowStatus.COMPLETED if matched else WorkflowStatus.FAILED
                )
                wf_rec.updated_at = datetime.now(timezone.utc)
                self.workflow_store.save(wf_rec)
