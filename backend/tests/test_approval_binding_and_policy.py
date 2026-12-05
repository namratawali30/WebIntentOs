from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from app.api import integrations as integrations_api
from app.api import workflows as workflows_api
from app.core import auth_dependencies
from app.core.intent_service import IntentService
from app.core.permission_manager import PermissionManager
from app.core.rate_limiter import auth_rate_limiter
from app.core.workflow_service import WorkflowService
from app.discovery.application_discovery import ApplicationDiscoveryService
from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.main import app
from app.providers.rule_based import RuleBasedIntentProvider
from app.registry.workflow_registry import WorkflowRegistry
from app.security.approval_binder import ApprovalBinder, compute_workflow_payload_hash
from app.security.credential_vault import CredentialVaultService
from app.storage.platform_store import PlatformStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore


def _setup_test_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, payment_amount_minor: int = 500_000):
    auth_rate_limiter.reset()
    u_store = UserStore(database_path=str(tmp_path / "users.db"))
    w_store = WorkflowStore(database_path=str(tmp_path / "workflows.db"))
    p_store = PlatformStore(database_path=str(tmp_path / "platform.db"))
    v_service = CredentialVaultService(store=p_store)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in {"/v1/payments", "/v1/refunds", "/v1/orders"}:
            return httpx.Response(200, json={"items": []})
        if path in {"/v1/settlements", "/v1/disputes"}:
            return httpx.Response(403, json={"error": {"code": "DISABLED", "description": "Disabled"}})
        if path == "/v1/payments/pay_PolicyTest01":
            return httpx.Response(
                200,
                json={
                    "id": "pay_PolicyTest01",
                    "amount": payment_amount_minor,
                    "currency": "INR",
                    "status": "captured",
                    "captured": True,
                    "amount_refunded": 0,
                    "created_at": 1764900000,
                },
            )
        if path == "/v1/payments/pay_PolicyTest01/refunds":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "description": "Missing"}})

    d_service = ApplicationDiscoveryService(
        store=p_store,
        vault_service=v_service,
        connector_factory=lambda **kw: RazorpayConnector(**kw, transport=httpx.MockTransport(mock_handler)),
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

    monkeypatch.setattr(auth_dependencies, "user_store", u_store)
    monkeypatch.setattr(integrations_api, "platform_store", p_store)
    monkeypatch.setattr(integrations_api, "vault_service", v_service)
    monkeypatch.setattr(integrations_api, "discovery_service", d_service)
    monkeypatch.setattr(workflows_api, "store", w_store)
    monkeypatch.setattr(workflows_api, "workflow_service", wf_service)

    return u_store, w_store, p_store, wf_service


def test_immutable_payload_hash_binding_step_up_caps_and_dual_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WEBINTENTOS_MAX_REFUND_MINOR", "200000")
    monkeypatch.setenv("WEBINTENTOS_DUAL_CONTROL_THRESHOLD_MINOR", "100000")
    monkeypatch.setenv("WEBINTENTOS_MAX_DAILY_CRITICAL_WRITES", "2")
    monkeypatch.setenv("WEBINTENTOS_REQUIRE_STEP_UP_FOR_CRITICAL", "true")

    _, w_store, p_store, wf_service = _setup_test_context(tmp_path, monkeypatch, payment_amount_minor=1_000_000)
    client = TestClient(app)

    client.post("/api/auth/register", json={"email": "creator@example.com", "password": "CreatorPassword123!"})
    client.post("/api/auth/register", json={"email": "reviewer@example.com", "password": "ReviewerPassword123!"})
    client.post("/api/auth/register", json={"email": "outsider@example.com", "password": "OutsiderPassword123!"})

    tok_creator = client.post(
        "/api/auth/login", json={"email": "creator@example.com", "password": "CreatorPassword123!"}
    ).json()["access_token"]
    tok_reviewer = client.post(
        "/api/auth/login", json={"email": "reviewer@example.com", "password": "ReviewerPassword123!"}
    ).json()["access_token"]
    tok_outsider = client.post(
        "/api/auth/login", json={"email": "outsider@example.com", "password": "OutsiderPassword123!"}
    ).json()["access_token"]

    h_creator = {"Authorization": f"Bearer {tok_creator}"}
    h_reviewer = {"Authorization": f"Bearer {tok_reviewer}"}
    h_outsider = {"Authorization": f"Bearer {tok_outsider}"}

    merchant_id = client.post(
        "/api/merchants",
        json={"display_name": "Policy Live Merchant", "environment_mode": "live"},
        headers=h_creator,
    ).json()["merchant_account_id"]
    client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay",
        json={"key_id": "rzp_live_PolicyKey12345", "key_secret": "PolicySecretValue12345"},
        headers=h_creator,
    )
    client.post(f"/api/merchants/{merchant_id}/integrations/razorpay/probe", headers=h_creator)

    # 1. Small refund (₹500 = 50000 minor < dual-control threshold) requires step-up password
    wf_small = client.post(
        "/api/workflows/from-plan",
        json={"prompt": "Refund ₹500 on payment pay_PolicyTest01", "merchant_account_id": merchant_id},
        headers=h_creator,
    ).json()
    wf_small_id = wf_small["workflow_id"]
    expected_hash = wf_small["approval_payload_hash"]
    assert len(expected_hash) == 64

    # Missing step-up password blocked with 403
    no_stepup = client.post(f"/api/workflows/{wf_small_id}/approve", json={}, headers=h_creator)
    assert no_stepup.status_code == 403
    assert "Step-up password" in no_stepup.json()["detail"]

    # Wrong expected_payload_hash blocked with 409
    bad_hash = client.post(
        f"/api/workflows/{wf_small_id}/approve",
        json={"expected_payload_hash": "0" * 64, "step_up_password": "CreatorPassword123!"},
        headers=h_creator,
    )
    assert bad_hash.status_code == 409

    # Valid approval with matching hash + step-up succeeds and issues bound ApprovalRecord
    approved = client.post(
        f"/api/workflows/{wf_small_id}/approve",
        json={"expected_payload_hash": expected_hash, "step_up_password": "CreatorPassword123!"},
        headers=h_creator,
    )
    assert approved.status_code == 200
    assert approved.json()["approval_id"].startswith("appr_")

    # Mutate workflow parameter post-approval -> ApprovalBinder MUST detect tampering!
    tampered = wf_service.get_workflow(wf_small_id, approved.json()["owner_id"])
    tampered.parameters.amount_minor = 999999
    w_store.save(tampered)
    binder = ApprovalBinder(p_store)
    with pytest.raises(ValueError, match="hash mismatch"):
        binder.consume_approval(workflow=tampered, execution_id="exec_tamper")

    # 2. High-value refund (₹1500 = 150000 minor >= dual-control threshold 100000)
    wf_dual = client.post(
        "/api/workflows/from-plan",
        json={"prompt": "Refund ₹1500 on payment pay_PolicyTest01", "merchant_account_id": merchant_id},
        headers=h_creator,
    ).json()
    wf_dual_id = wf_dual["workflow_id"]

    # Creator self-approval blocked with 403
    self_app = client.post(
        f"/api/workflows/{wf_dual_id}/approve",
        json={"step_up_password": "CreatorPassword123!"},
        headers=h_creator,
    )
    assert self_app.status_code == 403
    assert "Separation of duties" in self_app.json()["detail"]

    # Outsider cannot even see workflow (404)
    assert (
        client.post(
            f"/api/workflows/{wf_dual_id}/approve",
            json={"step_up_password": "OutsiderPassword123!"},
            headers=h_outsider,
        ).status_code
        == 404
    )

    # Creator explicitly delegates co-approver -> authorized reviewer approves cleanly with own step-up!
    client.post(
        f"/api/workflows/{wf_dual_id}/authorize-approver",
        json={"approver_email": "reviewer@example.com"},
        headers=h_creator,
    )
    reviewer_app = client.post(
        f"/api/workflows/{wf_dual_id}/approve",
        json={
            "expected_payload_hash": wf_dual["approval_payload_hash"],
            "step_up_password": "ReviewerPassword123!",
        },
        headers=h_reviewer,
    )
    assert reviewer_app.status_code == 200

    # 3. Single-transaction cap (₹3000 = 300000 > max 200000) blocked with 403
    wf_over_cap = client.post(
        "/api/workflows/from-plan",
        json={"prompt": "Refund ₹3000 on payment pay_PolicyTest01", "merchant_account_id": merchant_id},
        headers=h_creator,
    ).json()
    cap_resp = client.post(
        f"/api/workflows/{wf_over_cap['workflow_id']}/approve",
        json={"step_up_password": "CreatorPassword123!"},
        headers=h_creator,
    )
    assert cap_resp.status_code == 403
    assert "exceeds policy single-transaction cap" in cap_resp.json()["detail"]
