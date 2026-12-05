from datetime import datetime, timedelta, timezone
import hashlib
import sqlite3
from pathlib import Path

import pytest

from app.schemas.governance import (
    ApprovalDecisionStatus,
    ApprovalRecord,
    EnvironmentMode,
    IdempotencyRecord,
    IdempotencyStatus,
    IntegrationProvider,
    IntegrationRecord,
    IntegrationStatus,
    MerchantAccountRecord,
    ReconciliationRecord,
    ReconciliationStatus,
    WebhookEventRecord,
    WebhookProcessingStatus,
)
from app.storage.platform_store import PlatformStore


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_platform_store_schema_idempotency_and_restart_recovery(tmp_path: Path) -> None:
    db_path = str(tmp_path / "platform.db")
    store = PlatformStore(database_path=db_path)

    # Re-initializing on existing DB is idempotent
    PlatformStore(database_path=db_path)

    conn = sqlite3.connect(db_path)
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    conn.close()

    expected_tables = {
        "merchant_accounts",
        "integrations",
        "approvals",
        "idempotency_records",
        "reconciliation_records",
        "webhook_events",
        "audit_events",
    }
    assert expected_tables.issubset(tables)

    now = datetime.now(timezone.utc)
    merchant = MerchantAccountRecord(
        merchant_account_id="merch_live_001",
        owner_id="user_a",
        display_name="Acme Live Payments",
        environment_mode=EnvironmentMode.LIVE,
        created_at=now,
        updated_at=now,
    )
    store.save_merchant_account(merchant)

    restarted = PlatformStore(database_path=db_path)
    loaded = restarted.get_merchant_account_owned("merch_live_001", "user_a")
    assert loaded is not None
    assert loaded.display_name == "Acme Live Payments"
    assert restarted.get_merchant_account_owned("merch_live_001", "user_b") is None


def test_cross_owner_isolation_env_mode_and_public_projection(tmp_path: Path) -> None:
    store = PlatformStore(database_path=str(tmp_path / "platform.db"))
    now = datetime.now(timezone.utc)

    store.save_merchant_account(
        MerchantAccountRecord(
            merchant_account_id="merch_1",
            owner_id="owner_1",
            display_name="Merchant One",
            environment_mode=EnvironmentMode.LIVE,
            created_at=now,
            updated_at=now,
        )
    )

    # Different owner cannot hijack existing merchant_account_id
    with pytest.raises(PermissionError):
        store.save_merchant_account(
            MerchantAccountRecord(
                merchant_account_id="merch_1",
                owner_id="owner_2",
                display_name="Hijack Attempt",
                environment_mode=EnvironmentMode.LIVE,
                created_at=now,
                updated_at=now,
            )
        )

    # Mismatched environment mode (test key inside live merchant) must be blocked
    with pytest.raises(ValueError, match="environment_mode"):
        store.save_integration(
            IntegrationRecord(
                integration_id="int_bad",
                merchant_account_id="merch_1",
                owner_id="owner_1",
                provider=IntegrationProvider.RAZORPAY,
                environment_mode=EnvironmentMode.TEST,
                status=IntegrationStatus.ACTIVE,
                key_id_masked="rzp_test_****1234",
                credential_fingerprint="fp_1234567890abcdef",
                encrypted_credentials="sealed:super-secret-payload",
                created_at=now,
                updated_at=now,
            )
        )

    # Another user cannot attach an integration to owner_1's merchant
    with pytest.raises(PermissionError):
        store.save_integration(
            IntegrationRecord(
                integration_id="int_cross",
                merchant_account_id="merch_1",
                owner_id="owner_2",
                provider=IntegrationProvider.RAZORPAY,
                environment_mode=EnvironmentMode.LIVE,
                status=IntegrationStatus.ACTIVE,
                key_id_masked="rzp_live_****1234",
                credential_fingerprint="fp_1234567890abcdef",
                encrypted_credentials="sealed:super-secret-payload",
                created_at=now,
                updated_at=now,
            )
        )

    store.save_integration(
        IntegrationRecord(
            integration_id="int_live_1",
            merchant_account_id="merch_1",
            owner_id="owner_1",
            provider=IntegrationProvider.RAZORPAY,
            environment_mode=EnvironmentMode.LIVE,
            status=IntegrationStatus.ACTIVE,
            key_id_masked="rzp_live_****9876",
            credential_fingerprint="fp_abcdef1234567890",
            encrypted_credentials="sealed:ciphertext-never-returned",
            capabilities=["payments:read", "refunds:read"],
            created_at=now,
            updated_at=now,
        )
    )

    public_views = store.list_integrations_public("owner_1", "merch_1")
    assert len(public_views) == 1
    assert not hasattr(public_views[0], "encrypted_credentials")
    assert "encrypted_credentials" not in public_views[0].model_dump()
    assert public_views[0].key_id_masked == "rzp_live_****9876"
    assert store.list_integrations_public("owner_2", "merch_1") == []


def test_atomic_approval_binding_idempotency_recon_webhooks_and_audit_chain(tmp_path: Path) -> None:
    db_path = str(tmp_path / "platform.db")
    store = PlatformStore(database_path=db_path)
    now = datetime.now(timezone.utc)
    payload_hash = _sha("merch_1|wf_1|refund|pay_123|50000|INR")

    approval = ApprovalRecord(
        approval_id="appr_1",
        workflow_id="wf_1",
        owner_id="owner_1",
        merchant_account_id="merch_1",
        approver_id="approver_1",
        decision=ApprovalDecisionStatus.APPROVED,
        payload_hash=payload_hash,
        policy_version="v1",
        risk_level="critical",
        action_id="razorpay_create_refund",
        resource_id="pay_123",
        amount_minor=50000,
        currency="INR",
        expires_at=now + timedelta(minutes=30),
        created_at=now,
    )
    store.save_approval(approval)

    # Mismatched payload hash must fail without consuming approval
    with pytest.raises(ValueError, match="hash mismatch"):
        store.consume_approval_atomically(
            approval_id="appr_1",
            owner_id="owner_1",
            expected_payload_hash=_sha("tampered-amount"),
            execution_id="exec_1",
            now=now,
        )

    consumed = store.consume_approval_atomically(
        approval_id="appr_1",
        owner_id="owner_1",
        expected_payload_hash=payload_hash,
        execution_id="exec_1",
        now=now,
    )
    assert consumed.decision == ApprovalDecisionStatus.CONSUMED
    assert consumed.execution_id == "exec_1"

    # Re-consumption is blocked atomically
    with pytest.raises(ValueError, match="not consumable"):
        store.consume_approval_atomically(
            approval_id="appr_1",
            owner_id="owner_1",
            expected_payload_hash=payload_hash,
            execution_id="exec_2",
            now=now,
        )

    # Expired approval transitions to EXPIRED
    expired_approval = approval.model_copy(
        update={
            "approval_id": "appr_exp",
            "expires_at": now - timedelta(minutes=1),
        }
    )
    store.save_approval(expired_approval)
    with pytest.raises(PermissionError, match="expired"):
        store.consume_approval_atomically(
            approval_id="appr_exp",
            owner_id="owner_1",
            expected_payload_hash=payload_hash,
            execution_id="exec_3",
            now=now,
        )

    # Idempotency locks
    idem = IdempotencyRecord(
        idempotency_key="idem_wf_1_step_1",
        owner_id="owner_1",
        merchant_account_id="merch_1",
        workflow_id="wf_1",
        execution_id="exec_1",
        action_id="razorpay_create_refund",
        payload_hash=payload_hash,
        status=IdempotencyStatus.IN_PROGRESS,
        created_at=now,
        updated_at=now,
    )
    store.reserve_idempotency(idem)
    with pytest.raises(ValueError, match="already reserved"):
        store.reserve_idempotency(idem)
    updated_idem = store.update_idempotency_status(
        idempotency_key="idem_wf_1_step_1",
        status=IdempotencyStatus.REQUIRES_RECONCILIATION,
        response_summary={"reason": "timeout"},
    )
    assert updated_idem.status == IdempotencyStatus.REQUIRES_RECONCILIATION

    # Reconciliation record
    recon = ReconciliationRecord(
        reconciliation_id="recon_1",
        execution_id="exec_1",
        workflow_id="wf_1",
        owner_id="owner_1",
        merchant_account_id="merch_1",
        provider=IntegrationProvider.RAZORPAY,
        action_id="razorpay_create_refund",
        resource_id="pay_123",
        idempotency_key="idem_wf_1_step_1",
        status=ReconciliationStatus.PENDING,
        reason="Gateway timeout after POST /payments/pay_123/refund",
        created_at=now,
    )
    store.save_reconciliation(recon)
    assert len(store.list_reconciliations_by_owner("owner_1", ReconciliationStatus.PENDING)) == 1
    assert store.list_reconciliations_by_owner("owner_2") == []

    # Webhook deduplication
    evt = WebhookEventRecord(
        event_id="evt_rzp_1001",
        provider=IntegrationProvider.RAZORPAY,
        event_type="refund.processed",
        merchant_account_id="merch_1",
        signature_verified=True,
        payload_sha256=_sha('{"event":"refund.processed"}'),
        payload_json='{"event":"refund.processed"}',
        status=WebhookProcessingStatus.RECEIVED,
        received_at=now,
    )
    assert store.record_webhook_event_if_new(evt) is True
    assert store.record_webhook_event_if_new(evt) is False
    store.update_webhook_status(
        event_id="evt_rzp_1001",
        status=WebhookProcessingStatus.PROCESSED,
    )

    # Audit hash chain integrity & tamper detection
    store.append_audit_event(
        owner_id="owner_1",
        merchant_account_id="merch_1",
        actor_id="owner_1",
        event_type="approval.granted",
        resource_type="approval",
        resource_id="appr_1",
        payload={"amount_minor": 50000},
    )
    store.append_audit_event(
        owner_id="owner_1",
        merchant_account_id="merch_1",
        actor_id="owner_1",
        event_type="execution.reconciliation_required",
        resource_type="execution",
        resource_id="exec_1",
        payload={"reconciliation_id": "recon_1"},
    )
    valid, count = store.verify_audit_chain()
    assert valid is True
    assert count == 2

    # Tamper with event 1 directly in SQLite and verify chain breaks
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE audit_events SET event_hash = ? WHERE sequence_no = 1", ("f" * 64,))
    conn.commit()
    conn.close()
    valid_after_tamper, _ = store.verify_audit_chain()
    assert valid_after_tamper is False
