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
from app.schemas.workflow import WorkflowStatus
from app.security.credential_vault import CredentialVaultService
from app.storage.execution_store import ExecutionStore
from app.storage.platform_store import PlatformStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore


def test_production_readiness_checks_without_exposing_secrets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth_rate_limiter.reset()
    u_store = UserStore(database_path=str(tmp_path / "users.db"))
    p_store = PlatformStore(database_path=str(tmp_path / "platform.db"))
    monkeypatch.setattr(auth_dependencies, "user_store", u_store)
    monkeypatch.setattr(integrations_api, "platform_store", p_store)

    monkeypatch.setenv("WEBINTENTOS_ENV", "production")
    monkeypatch.setenv("WEBINTENTOS_SECRET_KEY", "prod-jwt-secret-key-at-least-32-chars!!")
    monkeypatch.setenv("WEBINTENTOS_DEBUG", "false")
    monkeypatch.setenv("WEBINTENTOS_ENABLE_DOCS", "false")
    monkeypatch.delenv("WEBINTENTOS_VAULT_MASTER_KEY", raising=False)

    client = TestClient(app)
    client.post("/api/auth/register", json={"email": "ops@example.com", "password": "StrongPassword123!"})
    tok = client.post(
        "/api/auth/login", json={"email": "ops@example.com", "password": "StrongPassword123!"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    not_ready = client.get("/api/audit/readiness", headers=headers)
    assert not_ready.status_code == 200
    assert not_ready.json()["ready_for_live_production"] is False
    assert "prod-jwt-secret-key" not in not_ready.text

    # Configure distinct dedicated vault master key -> production readiness passes
    monkeypatch.setenv("WEBINTENTOS_VAULT_MASTER_KEY", "dedicated-vault-master-key-32-chars!!")
    ready = client.get("/api/audit/readiness", headers=headers)
    assert ready.status_code == 200
    assert ready.json()["ready_for_live_production"] is True
    assert "dedicated-vault-master-key" not in ready.text


def test_full_end_to_end_live_read_only_and_explicitly_gated_write_lifecycle(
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

    state = {"refund_calls": 0, "refunded": False}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/payments":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "pay_LiveVerify001",
                            "amount": 150000,
                            "currency": "INR",
                            "status": "captured",
                            "captured": True,
                            "amount_refunded": 30000 if state["refunded"] else 0,
                            "created_at": 1764900000,
                        }
                    ]
                },
            )
        if path in {"/v1/refunds", "/v1/orders"}:
            return httpx.Response(200, json={"items": []})
        if path in {"/v1/settlements", "/v1/disputes"}:
            return httpx.Response(403, json={"error": {"code": "DISABLED", "description": "Disabled"}})
        if path == "/v1/payments/pay_LiveVerify001":
            return httpx.Response(
                200,
                json={
                    "id": "pay_LiveVerify001",
                    "amount": 150000,
                    "currency": "INR",
                    "status": "captured",
                    "captured": True,
                    "amount_refunded": 30000 if state["refunded"] else 0,
                    "created_at": 1764900000,
                },
            )
        if path == "/v1/payments/pay_LiveVerify001/refunds":
            return httpx.Response(200, json={"items": []})
        if request.method == "POST" and path == "/v1/payments/pay_LiveVerify001/refund":
            state["refund_calls"] += 1
            state["refunded"] = True
            return httpx.Response(
                200,
                json={
                    "id": "rfnd_LiveVerify001",
                    "amount": 30000,
                    "currency": "INR",
                    "payment_id": "pay_LiveVerify001",
                    "status": "processed",
                    "created_at": 1764900200,
                },
            )
        if path == "/v1/refunds/rfnd_LiveVerify001":
            return httpx.Response(
                200,
                json={
                    "id": "rfnd_LiveVerify001",
                    "amount": 30000,
                    "currency": "INR",
                    "payment_id": "pay_LiveVerify001",
                    "status": "processed",
                    "created_at": 1764900200,
                },
            )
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
    client.post("/api/auth/register", json={"email": "lead@example.com", "password": "StrongPassword123!"})
    tok = client.post(
        "/api/auth/login", json={"email": "lead@example.com", "password": "StrongPassword123!"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    merchant_id = client.post(
        "/api/merchants",
        json={"display_name": "Acme Production Live", "environment_mode": "live"},
        headers=headers,
    ).json()["merchant_account_id"]
    client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay",
        json={"key_id": "rzp_live_ProdVerify123", "key_secret": "ProdVerifySecretValue999"},
        headers=headers,
    )
    client.post(f"/api/merchants/{merchant_id}/integrations/razorpay/probe", headers=headers)

    # 1. Read-only live workflow (lists payments cleanly without triggering any mutation)
    read_wf = client.post(
        "/api/workflows/from-plan",
        json={"prompt": "Investigate Razorpay payments from 2026-11-01 to 2026-11-30", "merchant_account_id": merchant_id},
        headers=headers,
    ).json()
    client.post(f"/api/workflows/{read_wf['workflow_id']}/approve", json={}, headers=headers)
    read_exec = client.post(f"/api/executions/{read_wf['workflow_id']}", headers=headers)
    assert read_exec.status_code == 200
    assert read_exec.json()["status"] == ExecutionStatus.COMPLETED.value
    assert state["refund_calls"] == 0

    # 2. Explicitly gated refund write workflow
    write_wf = client.post(
        "/api/workflows/from-plan",
        json={"prompt": "Refund ₹300 on payment pay_LiveVerify001", "merchant_account_id": merchant_id},
        headers=headers,
    ).json()
    wf_id = write_wf["workflow_id"]

    # Attempting execution prior to approval is blocked
    assert client.post(f"/api/executions/{wf_id}", headers=headers).status_code == 409

    # Approve with exact payload hash + step-up password -> execute -> verified
    client.post(
        f"/api/workflows/{wf_id}/approve",
        json={"expected_payload_hash": write_wf["approval_payload_hash"], "step_up_password": "StrongPassword123!"},
        headers=headers,
    )
    write_exec = client.post(f"/api/executions/{wf_id}", headers=headers)
    assert write_exec.status_code == 200
    assert write_exec.json()["status"] == ExecutionStatus.COMPLETED.value
    assert write_exec.json()["evidence"]["verification"]["passed"] is True
    assert state["refund_calls"] == 1

    owner_id = u_store.get_by_email("lead@example.com")["user_id"]
    assert w_store.get_owned(wf_id, owner_id).status == WorkflowStatus.COMPLETED

    # 3. Verify intact SHA-256 audit chain and zero leaked raw secrets
    verify_resp = client.get("/api/audit/verify", headers=headers)
    assert verify_resp.status_code == 200
    assert verify_resp.json()["chain_valid"] is True
    assert verify_resp.json()["events_verified"] >= 5

    audit_events_resp = client.get("/api/audit/events", headers=headers)
    assert "ProdVerifySecretValue999" not in audit_events_resp.text
    assert "rzp_live_ProdVerify123" not in audit_events_resp.text
