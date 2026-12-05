from datetime import datetime, timezone
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import httpx
import pytest

from app.api import executions as executions_api
from app.api import integrations as integrations_api
from app.api import workflows as workflows_api
from app.audit.audit_logger import AuditService
from app.automation.browser_manager import BrowserManager
from app.automation.navigation import BrowserNavigation
from app.core import auth_dependencies
from app.core.intent_service import IntentService
from app.core.permission_manager import PermissionManager
from app.core.rate_limiter import auth_rate_limiter
from app.core.workflow_service import WorkflowService
from app.discovery.application_discovery import ApplicationDiscoveryService
from app.execution.action_handlers import ActionHandlers
from app.execution.execution_engine import ExecutionEngine
from app.execution.execution_logger import ExecutionLogger
from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.main import app
from app.providers.rule_based import RuleBasedIntentProvider
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.execution import ExecutionStatus
from app.schemas.governance import ReconciliationStatus
from app.schemas.workflow import WorkflowStatus
from app.security.credential_vault import CredentialVaultService
from app.storage.execution_store import ExecutionStore
from app.storage.platform_store import PlatformStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore


def _sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def test_webhook_hmac_dedup_replay_window_and_reconciliation_correlation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WEBINTENTOS_MAX_REFUND_MINOR", "500000")
    monkeypatch.setenv("WEBINTENTOS_DUAL_CONTROL_THRESHOLD_MINOR", "100000")
    monkeypatch.setenv("WEBINTENTOS_REQUIRE_STEP_UP_FOR_CRITICAL", "true")

    auth_rate_limiter.reset()
    u_store = UserStore(database_path=str(tmp_path / "users.db"))
    w_store = WorkflowStore(database_path=str(tmp_path / "workflows.db"))
    e_store = ExecutionStore(database_path=str(tmp_path / "executions.db"))
    p_store = PlatformStore(database_path=str(tmp_path / "platform.db"))
    v_service = CredentialVaultService(store=p_store)

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in {"/v1/payments", "/v1/refunds", "/v1/orders"}:
            return httpx.Response(200, json={"items": []})
        if path in {"/v1/settlements", "/v1/disputes"}:
            return httpx.Response(403, json={"error": {"code": "DISABLED", "description": "Disabled"}})
        if path == "/v1/payments/pay_Wh0000000001":
            return httpx.Response(
                200,
                json={
                    "id": "pay_Wh0000000001",
                    "amount": 100000,
                    "currency": "INR",
                    "status": "captured",
                    "captured": True,
                    "amount_refunded": 0,
                    "created_at": 1764900000,
                },
            )
        if path == "/v1/payments/pay_Wh0000000001/refunds":
            return httpx.Response(200, json={"items": []})
        if request.method == "POST" and path == "/v1/payments/pay_Wh0000000001/refund":
            raise httpx.ReadTimeout("Simulated socket timeout before webhook resolution")
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "description": "Missing"}})

    factory = lambda **kw: RazorpayConnector(**kw, transport=httpx.MockTransport(handler))
    d_service = ApplicationDiscoveryService(store=p_store, vault_service=v_service, connector_factory=factory)
    registry = WorkflowRegistry()
    perm = PermissionManager(registry=registry)
    wf_service = WorkflowService(
        intent_service=IntentService(provider=RuleBasedIntentProvider()),
        registry=registry,
        permission_manager=perm,
        store=w_store,
        platform_store=p_store,
        user_store=u_store,
    )
    engine = ExecutionEngine(
        registry=registry,
        permission_manager=perm,
        browser_manager=BrowserManager(),
        navigation=BrowserNavigation(),
        action_handlers=ActionHandlers(),
        logger=ExecutionLogger(),
        store=e_store,
        platform_store=p_store,
        vault_service=v_service,
        workflow_store=w_store,
        connector_factory=factory,
    )

    monkeypatch.setattr(auth_dependencies, "user_store", u_store)
    monkeypatch.setattr(integrations_api, "platform_store", p_store)
    monkeypatch.setattr(integrations_api, "vault_service", v_service)
    monkeypatch.setattr(integrations_api, "discovery_service", d_service)
    monkeypatch.setattr(workflows_api, "store", w_store)
    monkeypatch.setattr(workflows_api, "workflow_service", wf_service)
    monkeypatch.setattr(executions_api, "execution_store", e_store)
    monkeypatch.setattr(executions_api, "execution_engine", engine)

    client = TestClient(app)
    client.post("/api/auth/register", json={"email": "wh@example.com", "password": "StrongPassword123!"})
    tok = client.post(
        "/api/auth/login", json={"email": "wh@example.com", "password": "StrongPassword123!"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    webhook_secret = "WebhookTestSecretValue_123456"
    merchant_id = client.post(
        "/api/merchants",
        json={"display_name": "Webhook Live Merchant", "environment_mode": "live"},
        headers=headers,
    ).json()["merchant_account_id"]
    client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay",
        json={
            "key_id": "rzp_live_WhKey12345678",
            "key_secret": "WhSecretValue1234567",
            "webhook_secret": webhook_secret,
        },
        headers=headers,
    )
    client.post(f"/api/merchants/{merchant_id}/integrations/razorpay/probe", headers=headers)

    # Trigger a timeout execution that creates a PENDING reconciliation record
    wf = client.post(
        "/api/workflows/from-plan",
        json={"prompt": "Refund ₹200 on payment pay_Wh0000000001", "merchant_account_id": merchant_id},
        headers=headers,
    ).json()
    wf_id = wf["workflow_id"]
    client.post(
        f"/api/workflows/{wf_id}/approve",
        json={"expected_payload_hash": wf["approval_payload_hash"], "step_up_password": "StrongPassword123!"},
        headers=headers,
    )
    exec_rec = client.post(f"/api/executions/{wf_id}", headers=headers).json()
    assert exec_rec["status"] == ExecutionStatus.REQUIRES_RECONCILIATION.value

    now_ts = int(datetime.now(timezone.utc).timestamp())
    valid_payload = json.dumps(
        {
            "event": "refund.processed",
            "created_at": now_ts,
            "payload": {
                "refund": {
                    "entity": {
                        "id": "rfnd_Webhook00001",
                        "payment_id": "pay_Wh0000000001",
                        "amount": 20000,
                        "status": "processed",
                    }
                }
            },
        },
        separators=(",", ":"),
    ).encode("utf-8")

    # 1. Tampered signature rejected with 401
    bad_sig = client.post(
        f"/api/webhooks/razorpay/{merchant_id}",
        content=valid_payload,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": "0" * 64,
            "X-Razorpay-Event-Id": "evt_wh_001",
        },
    )
    assert bad_sig.status_code == 401

    # 2. Stale event outside replay window rejected even with valid HMAC
    stale_payload = json.dumps(
        {"event": "refund.processed", "created_at": now_ts - 99999, "payload": {}}
    ).encode("utf-8")
    stale_resp = client.post(
        f"/api/webhooks/razorpay/{merchant_id}",
        content=stale_payload,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": _sign(stale_payload, webhook_secret),
            "X-Razorpay-Event-Id": "evt_wh_stale",
        },
    )
    assert stale_resp.status_code == 400

    # 3. Valid webhook resolves pending reconciliation & syncs execution/workflow
    ok_resp = client.post(
        f"/api/webhooks/razorpay/{merchant_id}",
        content=valid_payload,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": _sign(valid_payload, webhook_secret),
            "X-Razorpay-Event-Id": "evt_wh_001",
        },
    )
    assert ok_resp.status_code == 200
    assert ok_resp.json()["status"] == "processed"
    assert ok_resp.json()["reconciled_count"] == 1

    owner_id = u_store.get_by_email("wh@example.com")["user_id"]
    recons = p_store.list_reconciliations_by_owner(owner_id)
    assert recons[0].status == ReconciliationStatus.MATCHED_SUCCEEDED
    assert e_store.get(exec_rec["execution_id"]).status == ExecutionStatus.COMPLETED
    assert w_store.get_owned(wf_id, owner_id).status == WorkflowStatus.COMPLETED

    # 4. Duplicate replay returns idempotent duplicate without double-processing
    dup_resp = client.post(
        f"/api/webhooks/razorpay/{merchant_id}",
        content=valid_payload,
        headers={
            "Content-Type": "application/json",
            "X-Razorpay-Signature": _sign(valid_payload, webhook_secret),
            "X-Razorpay-Event-Id": "evt_wh_001",
        },
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["status"] == "duplicate"

    # 5. Audit API verifies SHA-256 chain integrity & scrubs secrets
    AuditService(p_store).record(
        owner_id=owner_id,
        actor_id=owner_id,
        event_type="security.check",
        resource_type="merchant",
        resource_id=merchant_id,
        payload={"key_secret": "ShouldNeverBeStoredInAudit", "note": "ok"},
        merchant_account_id=merchant_id,
    )
    events_resp = client.get("/api/audit/events", headers=headers)
    assert events_resp.status_code == 200
    assert "ShouldNeverBeStoredInAudit" not in events_resp.text

    verify_ok = client.get("/api/audit/verify", headers=headers)
    assert verify_ok.status_code == 200
    assert verify_ok.json()["chain_valid"] is True

    # Tamper directly in SQLite and verify audit chain flags tampering
    conn = sqlite3.connect(str(tmp_path / "platform.db"))
    conn.execute("UPDATE audit_events SET prev_hash = ? WHERE sequence_no = 2", ("a" * 64,))
    conn.commit()
    conn.close()
    verify_tampered = client.get("/api/audit/verify", headers=headers)
    assert verify_tampered.status_code == 200
    assert verify_tampered.json()["chain_valid"] is False
