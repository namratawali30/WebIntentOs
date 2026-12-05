from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import jwt
import pytest
from fastapi.testclient import TestClient

from app.api import executions as executions_api
from app.api import workflows as workflows_api
from app.automation.browser_manager import BrowserManager
from app.automation.navigation import BrowserNavigation
from app.core import auth_dependencies
from app.core.intent_service import IntentService
from app.core.permission_manager import PermissionManager
from app.core.rate_limiter import auth_rate_limiter
from app.core.security import JWT_ALGORITHM, get_secret_key
from app.core.workflow_service import WorkflowService
from app.execution.action_handlers import ActionHandlers
from app.execution.execution_engine import ExecutionEngine
from app.execution.execution_logger import ExecutionLogger
from app.main import app
from app.providers.rule_based import RuleBasedIntentProvider
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.intent import IntentParameters, IntentType, WorkflowStep
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.storage.execution_store import ExecutionStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore


@pytest.fixture()
def auth_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth_rate_limiter.reset()

    user_store = UserStore(database_path=str(tmp_path / "users.db"))
    workflow_store = WorkflowStore(database_path=str(tmp_path / "workflows.db"))
    execution_store = ExecutionStore(database_path=str(tmp_path / "executions.db"))

    registry = WorkflowRegistry()
    permission_manager = PermissionManager(registry=registry)
    workflow_service = WorkflowService(
        intent_service=IntentService(provider=RuleBasedIntentProvider()),
        registry=registry,
        permission_manager=permission_manager,
        store=workflow_store,
    )
    execution_engine = ExecutionEngine(
        registry=registry,
        permission_manager=permission_manager,
        browser_manager=BrowserManager(),
        navigation=BrowserNavigation(),
        action_handlers=ActionHandlers(),
        logger=ExecutionLogger(),
        store=execution_store,
    )

    monkeypatch.setattr(auth_dependencies, "user_store", user_store)
    monkeypatch.setattr(workflows_api, "store", workflow_store)
    monkeypatch.setattr(workflows_api, "workflow_service", workflow_service)
    monkeypatch.setattr(executions_api, "execution_store", execution_store)
    monkeypatch.setattr(executions_api, "execution_engine", execution_engine)

    return {
        "client": TestClient(app),
        "user_store": user_store,
        "workflow_store": workflow_store,
        "execution_store": execution_store,
        "execution_engine": execution_engine,
    }


def _register_and_login(client: TestClient, email: str, password: str = "StrongPassword123!") -> str:
    reg = client.post("/api/auth/register", json={"email": email, "password": password})
    assert reg.status_code == 201
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    return login.json()["access_token"]


def test_registration_normalization_hashing_and_duplicates(auth_client) -> None:
    client: TestClient = auth_client["client"]
    user_store: UserStore = auth_client["user_store"]

    password = "VerySecurePassword123!"
    reg = client.post(
        "/api/auth/register",
        json={"email": "Alice.Ops@Example.COM", "password": password},
    )
    assert reg.status_code == 201
    body = reg.json()
    assert body["email"] == "alice.ops@example.com"

    stored = user_store.get_by_email("alice.ops@example.com")
    assert stored is not None
    assert stored["password_hash"] != password
    assert stored["password_hash"].startswith("$argon2")

    dup = client.post(
        "/api/auth/register",
        json={"email": "alice.ops@example.com", "password": password},
    )
    assert dup.status_code == 409


def test_login_logout_and_token_validation(auth_client) -> None:
    client: TestClient = auth_client["client"]
    token = _register_and_login(client, "bob@example.com", "BobSecretPassword123!")

    # Valid token accesses /me
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    user_id = me.json()["user_id"]

    # Invalid password rejected
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "bob@example.com", "password": "WrongPassword123!"},
    )
    assert bad_login.status_code == 401

    # Logout revokes current token
    logout = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert logout.status_code == 200
    after_logout = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert after_logout.status_code == 401

    # Expired token rejected
    now = datetime.now(timezone.utc)
    expired_token = jwt.encode(
        {
            "sub": user_id,
            "jti": "expired-jti",
            "iat": now - timedelta(minutes=60),
            "exp": now - timedelta(minutes=1),
            "type": "access",
        },
        get_secret_key(),
        algorithm=JWT_ALGORITHM,
    )
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"}).status_code
        == 401
    )

    # Tampered token rejected
    assert (
        client.get("/api/auth/me", headers={"Authorization": "Bearer invalid.jwt.token"}).status_code
        == 401
    )


def test_missing_token_rejected_on_all_protected_endpoints(auth_client) -> None:
    client: TestClient = auth_client["client"]

    endpoints = [
        ("GET", "/api/auth/me"),
        ("POST", "/api/auth/logout"),
        ("POST", "/api/workflows/preview"),
        ("GET", "/api/workflows/"),
        ("GET", "/api/workflows/some-id"),
        ("POST", "/api/workflows/some-id/approve"),
        ("POST", "/api/workflows/some-id/reject"),
        ("POST", "/api/executions/some-id"),
        ("GET", "/api/executions/record/some-exec"),
        ("GET", "/api/executions/workflow/some-id"),
    ]
    for method, path in endpoints:
        resp = client.request(method, path)
        assert resp.status_code == 401, f"{method} {path} returned {resp.status_code}"


def test_auth_rate_limiting(auth_client, monkeypatch: pytest.MonkeyPatch) -> None:
    client: TestClient = auth_client["client"]
    monkeypatch.setenv("AUTH_LOGIN_RATE_LIMIT", "3")
    monkeypatch.setenv("AUTH_REGISTER_RATE_LIMIT", "2")
    monkeypatch.setenv("AUTH_RATE_WINDOW_SECONDS", "60")

    for idx in range(2):
        r = client.post(
            "/api/auth/register",
            json={"email": f"rate{idx}@example.com", "password": "StrongPassword123!"},
        )
        assert r.status_code == 201

    r_blocked = client.post(
        "/api/auth/register",
        json={"email": "rate_extra@example.com", "password": "StrongPassword123!"},
    )
    assert r_blocked.status_code == 429
    assert "Retry-After" in r_blocked.headers

    for _ in range(3):
        login_attempt = client.post(
            "/api/auth/login",
            json={"email": "rate0@example.com", "password": "WrongPassword!"},
        )
        assert login_attempt.status_code == 401

    login_blocked = client.post(
        "/api/auth/login",
        json={"email": "rate0@example.com", "password": "StrongPassword123!"},
    )
    assert login_blocked.status_code == 429
    assert "Retry-After" in login_blocked.headers


def test_cross_user_authorization_and_legacy_isolation(
    auth_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client: TestClient = auth_client["client"]
    workflow_store: WorkflowStore = auth_client["workflow_store"]
    engine: ExecutionEngine = auth_client["execution_engine"]

    token_a = _register_and_login(client, "usera@example.com")
    token_b = _register_and_login(client, "userb@example.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Legacy unowned workflow in DB must not be visible to either user
    now = datetime.now(timezone.utc)
    workflow_store.save(
        WorkflowRecord(
            workflow_id="legacy-unowned-wf",
            owner_id=None,
            intent=IntentType.PAYMENT_INVESTIGATION,
            description="Legacy",
            parameters=IntentParameters(status="failed"),
            steps=[WorkflowStep(action="filter_transactions", description="Filter", requires_approval=False)],
            confidence=0.9,
            status=WorkflowStatus.APPROVED,
            approval_message="Approve",
            created_at=now,
            updated_at=now,
        )
    )
    assert client.get("/api/workflows/legacy-unowned-wf", headers=headers_a).status_code == 404
    assert client.post("/api/executions/legacy-unowned-wf", headers=headers_a).status_code == 404

    # User B creates, approves, and executes a workflow
    preview_b = client.post(
        "/api/workflows/preview",
        json={"prompt": "Investigate failed payments in November 2026."},
        headers=headers_b,
    )
    assert preview_b.status_code == 200
    wf_b_id = preview_b.json()["workflow_id"]

    # User A cannot retrieve, approve, reject, or execute User B's workflow
    assert client.get(f"/api/workflows/{wf_b_id}", headers=headers_a).status_code == 404
    assert client.post(f"/api/workflows/{wf_b_id}/approve", headers=headers_a).status_code == 404
    assert (
        client.post(
            f"/api/workflows/{wf_b_id}/reject",
            json={"reason": "hijack"},
            headers=headers_a,
        ).status_code
        == 404
    )
    assert client.post(f"/api/executions/{wf_b_id}", headers=headers_a).status_code == 404

    # User B approves & executes
    assert client.post(f"/api/workflows/{wf_b_id}/approve", headers=headers_b).status_code == 200

    class FakeSession:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(engine.browser_manager, "session", lambda: FakeSession())
    monkeypatch.setattr(engine.navigation, "open_dashboard", AsyncMock(return_value=None))
    monkeypatch.setattr(
        engine.action_handlers,
        "execute",
        AsyncMock(return_value={"action": "filter_transactions", "record_count": 1}),
    )

    exec_b = client.post(f"/api/executions/{wf_b_id}", headers=headers_b)
    assert exec_b.status_code == 200
    exec_b_id = exec_b.json()["execution_id"]

    # User A cannot read User B's execution record or execution list
    assert client.get(f"/api/executions/record/{exec_b_id}", headers=headers_a).status_code == 404
    assert client.get(f"/api/executions/workflow/{wf_b_id}", headers=headers_a).status_code == 404
    assert client.get("/api/workflows/", headers=headers_a).json() == []


def test_workflow_lifecycle_approval_rejection_and_execution_guards(auth_client) -> None:
    client: TestClient = auth_client["client"]
    token = _register_and_login(client, "lifecycle@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Pending workflow cannot execute
    p1 = client.post(
        "/api/workflows/preview",
        json={"prompt": "Show orders in December 2026."},
        headers=headers,
    )
    assert p1.status_code == 200
    wf1 = p1.json()["workflow_id"]
    assert p1.json()["status"] == "pending_approval"
    assert client.post(f"/api/executions/{wf1}", headers=headers).status_code == 409

    # 2. Rejecting workflow blocks execution and further approval
    rej = client.post(
        f"/api/workflows/{wf1}/reject",
        json={"reason": "Not needed"},
        headers=headers,
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "rejected"
    assert rej.json()["rejection_reason"] == "Not needed"
    assert client.post(f"/api/executions/{wf1}", headers=headers).status_code == 409
    assert client.post(f"/api/workflows/{wf1}/approve", headers=headers).status_code == 409
