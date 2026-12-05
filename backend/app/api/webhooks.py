from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status

from app.api import executions as executions_api
from app.api import integrations as integrations_api
from app.api import workflows as workflows_api
from app.schemas.execution import ExecutionStatus
from app.schemas.governance import (
    EnvironmentMode,
    IdempotencyStatus,
    IntegrationProvider,
    ReconciliationStatus,
    WebhookEventRecord,
    WebhookProcessingStatus,
)
from app.schemas.workflow import WorkflowStatus
from app.security.credential_vault import unseal_payload
from app.security.redaction import redact_text


router = APIRouter(
    prefix="/api/webhooks",
    tags=["Webhooks"],
)


def _webhook_max_age_seconds() -> int:
    raw = os.getenv("WEBINTENTOS_WEBHOOK_MAX_AGE_SECONDS", "3600")
    try:
        return max(60, int(raw))
    except ValueError:
        return 3600


def verify_razorpay_webhook_signature(
    *,
    raw_body: bytes,
    signature_header: str,
    webhook_secret: str,
) -> bool:
    """Verify X-Razorpay-Signature HMAC-SHA256 digest over exact raw request bytes."""
    expected = hmac.new(
        webhook_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature_header.strip().lower())


def _resolve_merchant_webhook_secret(merchant_account_id: str) -> tuple[str, str]:
    """
    Look up owner_id and unsealed Razorpay webhook_secret for a specific merchant_account_id
    without exposing secrets outside this module.
    """
    p_store = integrations_api.platform_store
    with p_store._get_connection() as conn:  # internal server lookup for unauthenticated webhook route
        row = conn.execute(
            """
            SELECT owner_id, environment_mode, status, record_data
            FROM integrations
            WHERE merchant_account_id = ? AND provider = ?
            LIMIT 1
            """,
            (merchant_account_id, IntegrationProvider.RAZORPAY.value),
        ).fetchone()
    if row is None:
        raise LookupError("Merchant Razorpay integration not found.")
    if row["status"] != "active":
        raise PermissionError("Merchant integration is not active.")

    rec = p_store.get_integration_internal(
        owner_id=row["owner_id"],
        merchant_account_id=merchant_account_id,
        provider=IntegrationProvider.RAZORPAY,
        environment_mode=EnvironmentMode(row["environment_mode"]),
    )
    if rec is None:
        raise LookupError("Merchant Razorpay integration not found.")

    creds = unseal_payload(
        rec.encrypted_credentials,
        owner_id=rec.owner_id,
        merchant_account_id=merchant_account_id,
        provider=IntegrationProvider.RAZORPAY,
        environment_mode=rec.environment_mode,
    )
    webhook_secret = creds.get("webhook_secret")
    if not webhook_secret or not isinstance(webhook_secret, str):
        raise PermissionError("Webhook secret is not configured for this merchant integration.")
    return rec.owner_id, webhook_secret


def _correlate_pending_reconciliations(
    *,
    owner_id: str,
    merchant_account_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> int:
    """Update pending reconciliations and workflows when Razorpay delivers authoritative webhook state."""
    p_store = integrations_api.platform_store
    e_store = executions_api.execution_store
    w_store = workflows_api.store

    refund_entity = (
        payload.get("payload", {}).get("refund", {}).get("entity", {})
        if isinstance(payload.get("payload"), dict)
        else {}
    )
    payment_entity = (
        payload.get("payload", {}).get("payment", {}).get("entity", {})
        if isinstance(payload.get("payload"), dict)
        else {}
    )

    target_payment_id = refund_entity.get("payment_id") or payment_entity.get("id")
    provider_ref_id = refund_entity.get("id") or payment_entity.get("id")
    if not target_payment_id:
        return 0

    matched_count = 0
    pending = p_store.list_reconciliations_by_owner(
        owner_id,
        status=ReconciliationStatus.PENDING,
    )
    succeeded_events = {"refund.processed", "refund.created", "payment.captured"}
    failed_events = {"refund.failed", "payment.failed"}
    if event_type not in succeeded_events and event_type not in failed_events:
        return 0

    matched_ok = event_type in succeeded_events
    now = datetime.now(timezone.utc)

    for rec in pending:
        if rec.merchant_account_id != merchant_account_id or rec.resource_id != target_payment_id:
            continue

        rec.status = (
            ReconciliationStatus.MATCHED_SUCCEEDED
            if matched_ok
            else ReconciliationStatus.MATCHED_FAILED
        )
        rec.resolved_at = now
        rec.resolved_by = "webhook:razorpay"
        rec.provider_state = {"event_type": event_type, "provider_reference_id": provider_ref_id}
        p_store.save_reconciliation(rec)

        if rec.idempotency_key:
            p_store.update_idempotency_status(
                idempotency_key=rec.idempotency_key,
                status=IdempotencyStatus.SUCCEEDED if matched_ok else IdempotencyStatus.FAILED,
                provider_reference_id=provider_ref_id,
                response_summary={"webhook_event": event_type},
            )

        exec_rec = e_store.get(rec.execution_id)
        if exec_rec is not None:
            exec_rec.status = ExecutionStatus.COMPLETED if matched_ok else ExecutionStatus.FAILED
            exec_rec.finished_at = now
            if matched_ok:
                exec_rec.error_message = None
                exec_rec.exception_type = None
            e_store.save(exec_rec)

        wf_rec = w_store.get_owned(rec.workflow_id, owner_id)
        if wf_rec is not None:
            wf_rec.status = WorkflowStatus.COMPLETED if matched_ok else WorkflowStatus.FAILED
            wf_rec.updated_at = now
            w_store.save(wf_rec)

        p_store.append_audit_event(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            actor_id="webhook:razorpay",
            event_type="webhook.reconciliation_matched",
            resource_type="reconciliation",
            resource_id=rec.reconciliation_id,
            payload={"event_type": event_type, "provider_reference_id": provider_ref_id},
        )
        matched_count += 1

    return matched_count


async def _process_razorpay_webhook(
    *,
    request: Request,
    merchant_account_id: str,
) -> dict[str, Any]:
    raw_body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "").strip()
    if not signature:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-Razorpay-Signature header.",
        )

    try:
        owner_id, webhook_secret = _resolve_merchant_webhook_secret(merchant_account_id)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

    if not verify_razorpay_webhook_signature(
        raw_body=raw_body,
        signature_header=signature,
        webhook_secret=webhook_secret,
    ):
        integrations_api.platform_store.append_audit_event(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            actor_id="webhook:razorpay",
            event_type="webhook.signature_rejected",
            resource_type="webhook",
            resource_id=hashlib.sha256(raw_body).hexdigest()[:24],
            payload={"reason": "invalid_hmac_signature"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Razorpay webhook signature.",
        )

    try:
        parsed = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON webhook body.") from exc

    if not isinstance(parsed, dict) or not parsed.get("event"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Missing webhook event type.")

    event_created = parsed.get("created_at")
    if isinstance(event_created, (int, float)):
        age = datetime.now(timezone.utc).timestamp() - float(event_created)
        if age > _webhook_max_age_seconds():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Webhook event timestamp outside allowed replay window.",
            )

    payload_sha = hashlib.sha256(raw_body).hexdigest()
    event_id = request.headers.get("X-Razorpay-Event-Id", "").strip() or f"rzp_{payload_sha[:24]}"
    event_type = str(parsed["event"])
    now = datetime.now(timezone.utc)

    evt_record = WebhookEventRecord(
        event_id=event_id,
        provider=IntegrationProvider.RAZORPAY,
        event_type=event_type,
        merchant_account_id=merchant_account_id,
        signature_verified=True,
        payload_sha256=payload_sha,
        payload_json=redact_text(raw_body.decode("utf-8", errors="replace")),
        status=WebhookProcessingStatus.RECEIVED,
        received_at=now,
    )
    is_new = integrations_api.platform_store.record_webhook_event_if_new(evt_record)
    if not is_new:
        return {"status": "duplicate", "event_id": event_id}

    try:
        reconciled = _correlate_pending_reconciliations(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            event_type=event_type,
            payload=parsed,
        )
        integrations_api.platform_store.update_webhook_status(
            event_id=event_id,
            status=WebhookProcessingStatus.PROCESSED,
        )
        integrations_api.platform_store.append_audit_event(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            actor_id="webhook:razorpay",
            event_type="webhook.processed",
            resource_type="webhook",
            resource_id=event_id,
            payload={"event_type": event_type, "reconciled_count": reconciled},
        )
    except Exception as exc:
        integrations_api.platform_store.update_webhook_status(
            event_id=event_id,
            status=WebhookProcessingStatus.FAILED,
            error_message=redact_text(str(exc))[:300],
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process verified webhook event.",
        ) from exc

    return {
        "status": "processed",
        "event_id": event_id,
        "event_type": event_type,
        "reconciled_count": reconciled,
    }


@router.post("/razorpay/{merchant_account_id}")
async def receive_razorpay_webhook_for_merchant(
    merchant_account_id: str,
    request: Request,
) -> dict[str, Any]:
    return await _process_razorpay_webhook(
        request=request,
        merchant_account_id=merchant_account_id,
    )


@router.post("/razorpay")
async def receive_razorpay_webhook(
    request: Request,
    merchant_account_id: str = Query(..., min_length=3, max_length=128),
) -> dict[str, Any]:
    return await _process_razorpay_webhook(
        request=request,
        merchant_account_id=merchant_account_id,
    )
