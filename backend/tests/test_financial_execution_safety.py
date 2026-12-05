from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from app.api import executions as executions_api
from app.api import integrations as integrations_api
from app.api import workflows as workflows_api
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
from app.schemas.governance import (
    ApprovalDecisionStatus,
    IdempotencyStatus,
    ReconciliationStatus,
)
from app.schemas.workflow import WorkflowStatus
from app.security.credential_vault import CredentialVaultService
from app.storage.execution_store import ExecutionStore
from app.storage.platform_store import PlatformStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore


def _build_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    handler,
):
    auth_rate_limiter.reset()
    u_store = UserStore(database_path=str(tmp_path / "users.db"))
    w_store = WorkflowStore(database_path=str(tmp_path / "workflows.db"))
    e_store = ExecutionStore(database_path=str(tmp_path / "executions.db"))
    p_store = PlatformStore(database_path=str(tmp_path / "platform.db"))
    v_service = CredentialVaultService(store=p_store)

    def factory(**kw):
        return RazorpayConnector(**kw, transport=httpx.MockTransport(handler))

    d_service = ApplicationDiscoveryService(
        store=p_store,
        vault_service=v_service,
        connector_factory=factory,
    )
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
    client.post("/api/auth/register", json={"email": "fin@example.com", "password": "StrongPassword123!"})
    tok = client.post(
        "/api/auth/login", json={"email": "fin@example.com", "password": "StrongPassword123!"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    merchant_id = client.post(
        "/api/merchants",
        json={"display_name": "Fin Safety Live", "environment_mode": "live"},
        headers=headers,
    ).json()["merchant_account_id"]
    client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay",
        json={"key_id": "rzp_live_FinKey1234567", "key_secret": "FinSecretValue123456"},
        headers=headers,
    )
    client.post(f"/api/merchants/{merchant_id}/integrations/razorpay/probe", headers=headers)
    owner_id = u_store.get_by_email("fin@example.com")["user_id"]
    return client, headers, merchant_id, owner_id, p_store, w_store


def test_live_razorpay_refund_idempotency_verification_and_duplicate_block(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WEBINTENTOS_MAX_REFUND_MINOR", "500000")
    monkeypatch.setenv("WEBINTENTOS_DUAL_CONTROL_THRESHOLD_MINOR", "100000")
    monkeypatch.setenv("WEBINTENTOS_REQUIRE_STEP_UP_FOR_CRITICAL", "true")

    state = {"amount_refunded": 0, "refund_created": False, "refund_posts": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in {"/v1/payments", "/v1/refunds", "/v1/orders"}:
            return httpx.Response(200, json={"items": []})
        if path in {"/v1/settlements", "/v1/disputes"}:
            return httpx.Response(403, json={"error": {"code": "DISABLED", "description": "Disabled"}})
        if path == "/v1/payments/pay_Exec00000001":
            return httpx.Response(
                200,
                json={
                    "id": "pay_Exec00000001",
                    "amount": 100000,
                    "currency": "INR",
                    "status": "captured",
                    "captured": True,
                    "amount_refunded": state["amount_refunded"],
                    "created_at": 1764900000,
                },
            )
        if path == "/v1/payments/pay_Exec00000001/refunds":
            items = (
                [
                    {
                        "id": "rfnd_Exec00000001",
                        "amount": 25000,
                        "currency": "INR",
                        "payment_id": "pay_Exec00000001",
                        "status": "processed",
                        "created_at": 1764900100,
                    }
                ]
                if state["refund_created"]
                else []
            )
            return httpx.Response(200, json={"items": items})
        if request.method == "POST" and path == "/v1/payments/pay_Exec00000001/refund":
            state["refund_posts"] += 1
            assert request.headers.get("X-Idempotency-Key", "").startswith("idem_")
            state["amount_refunded"] = 25000
            state["refund_created"] = True
            return httpx.Response(
                200,
                json={
                    "id": "rfnd_Exec00000001",
                    "amount": 25000,
                    "currency": "INR",
                    "payment_id": "pay_Exec00000001",
                    "status": "processed",
                    "created_at": 1764900100,
                },
            )
        if path == "/v1/refunds/rfnd_Exec00000001":
            return httpx.Response(
                200,
                json={
                    "id": "rfnd_Exec00000001",
                    "amount": 25000,
                    "currency": "INR",
                    "payment_id": "pay_Exec00000001",
                    "status": "processed",
                    "created_at": 1764900100,
                },
            )
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "description": "Missing"}})

    client, headers, merchant_id, owner_id, p_store, w_store = _build_env(tmp_path, monkeypatch, handler)

    wf = client.post(
        "/api/workflows/from-plan",
        json={"prompt": "Refund ₹250 on payment pay_Exec00000001", "merchant_account_id": merchant_id},
        headers=headers,
    ).json()
    wf_id = wf["workflow_id"]

    app_resp = client.post(
        f"/api/workflows/{wf_id}/approve",
        json={"expected_payload_hash": wf["approval_payload_hash"], "step_up_password": "StrongPassword123!"},
        headers=headers,
    )
    assert app_resp.status_code == 200

    exec_resp = client.post(f"/api/executions/{wf_id}", headers=headers)
    assert exec_resp.status_code == 200
    body = exec_resp.json()
    assert body["status"] == ExecutionStatus.COMPLETED.value
    assert body["evidence"]["verification"]["passed"] is True
    assert state["refund_posts"] == 1

    # Approval consumed and workflow transitioned to terminal COMPLETED
    consumed_app = p_store.get_latest_approval_for_workflow(wf_id, owner_id)
    assert consumed_app is not None
    assert consumed_app.decision == ApprovalDecisionStatus.CONSUMED
    assert w_store.get_owned(wf_id, owner_id).status == WorkflowStatus.COMPLETED

    # Idempotency record marked SUCCEEDED with rfnd_* reference
    idem = p_store.get_idempotency_owned(
        f"idem_{wf_id[:48]}_razorpay_create_refund",
        owner_id,
    )
    assert idem is not None
    assert idem.status == IdempotencyStatus.SUCCEEDED
    assert idem.provider_reference_id == "rfnd_Exec00000001"

    # Re-executing the same workflow is blocked with 409 Conflict
    dup = client.post(f"/api/executions/{wf_id}", headers=headers)
    assert dup.status_code == 409
    assert state["refund_posts"] == 1


def test_timeout_triggers_reconciliation_and_live_recovery_and_tamper_blocks_pre_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WEBINTENTOS_MAX_REFUND_MINOR", "500000")
    monkeypatch.setenv("WEBINTENTOS_DUAL_CONTROL_THRESHOLD_MINOR", "100000")
    monkeypatch.setenv("WEBINTENTOS_REQUIRE_STEP_UP_FOR_CRITICAL", "true")

    state = {"refund_posts": 0, "provider_applied_after_timeout": True, "wf_id": ""}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in {"/v1/payments", "/v1/refunds", "/v1/orders"}:
            return httpx.Response(200, json={"items": []})
        if path in {"/v1/settlements", "/v1/disputes"}:
            return httpx.Response(403, json={"error": {"code": "DISABLED", "description": "Disabled"}})
        if path == "/v1/payments/pay_Timeout00001":
            return httpx.Response(
                200,
                json={
                    "id": "pay_Timeout00001",
                    "amount": 100000,
                    "currency": "INR",
                    "status": "captured",
                    "captured": True,
                    "amount_refunded": 20000 if state["refund_posts"] > 0 and state["provider_applied_after_timeout"] else 0,
                    "created_at": 1764900000,
                },
            )
        if path == "/v1/payments/pay_Timeout00001/refunds":
            items = []
            if state["refund_posts"] > 0 and state["provider_applied_after_timeout"]:
                items.append(
                    {
                        "id": "rfnd_Recovered001",
                        "amount": 20000,
                        "currency": "INR",
                        "payment_id": "pay_Timeout00001",
                        "receipt": f"wf_{state['wf_id'][:24]}",
                        "status": "processed",
                        "created_at": 1764900500,
                    }
                )
            return httpx.Response(200, json={"items": items})
        if request.method == "POST" and path == "/v1/payments/pay_Timeout00001/refund":
            state["refund_posts"] += 1
            raise httpx.ReadTimeout("Simulated socket read timeout after sending POST refund")
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "description": "Missing"}})

    client, headers, merchant_id, owner_id, p_store, w_store = _build_env(tmp_path, monkeypatch, handler)

    # First check: tampered parameter after approval blocks execution BEFORE calling POST /refund
    wf_tamper = client.post(
        "/api/workflows/from-plan",
        json={"prompt": "Refund ₹200 on payment pay_Timeout00001", "merchant_account_id": merchant_id},
        headers=headers,
    ).json()
    client.post(
        f"/api/workflows/{wf_tamper['workflow_id']}/approve",
        json={"expected_payload_hash": wf_tamper["approval_payload_hash"], "step_up_password": "StrongPassword123!"},
        headers=headers,
    )
    tampered_rec = w_store.get_owned(wf_tamper["workflow_id"], owner_id)
    tampered_rec.parameters.amount_minor = 40000
    w_store.save(tampered_rec)
    tamper_exec = client.post(f"/api/executions/{wf_tamper['workflow_id']}", headers=headers)
    assert tamper_exec.status_code == 409
    assert state["refund_posts"] == 0

    # Second workflow: valid execution hits ReadTimeout -> transitions to REQUIRES_RECONCILIATION
    wf_ok = client.post(
        "/api/workflows/from-plan",
        json={"prompt": "Refund ₹200 on payment pay_Timeout00001", "merchant_account_id": merchant_id},
        headers=headers,
    ).json()
    wf_id = wf_ok["workflow_id"]
    state["wf_id"] = wf_id
    client.post(
        f"/api/workflows/{wf_id}/approve",
        json={"expected_payload_hash": wf_ok["approval_payload_hash"], "step_up_password": "StrongPassword123!"},
        headers=headers,
    )

    exec_resp = client.post(f"/api/executions/{wf_id}", headers=headers)
    assert exec_resp.status_code == 200
    assert exec_resp.json()["status"] == ExecutionStatus.REQUIRES_RECONCILIATION.value
    assert state["refund_posts"] == 1  # Zero automatic retries on POST timeout!
    assert w_store.get_owned(wf_id, owner_id).status == WorkflowStatus.REQUIRES_RECONCILIATION

    recons = client.get("/api/executions/reconciliations?status=pending", headers=headers).json()
    assert len(recons) == 1
    recon_id = recons[0]["reconciliation_id"]

    # Reconcile against live Razorpay detects rfnd_Recovered001 & completes execution cleanly
    rec_resp = client.post(f"/api/executions/reconciliations/{recon_id}/reconcile", headers=headers)
    assert rec_resp.status_code == 200
    assert rec_resp.json()["status"] == ReconciliationStatus.MATCHED_SUCCEEDED.value

    updated_exec = client.get(f"/api/executions/record/{exec_resp.json()['execution_id']}", headers=headers).json()
    assert updated_exec["status"] == ExecutionStatus.COMPLETED.value
    assert w_store.get_owned(wf_id, owner_id).status == WorkflowStatus.COMPLETED
