from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import workflows as workflows_api
from app.core import auth_dependencies
from app.core.intent_service import IntentService
from app.core.permission_manager import PermissionManager
from app.core.rate_limiter import auth_rate_limiter
from app.core.workflow_service import WorkflowService
from app.main import app, create_app
from app.providers.rule_based import RuleBasedIntentProvider
from app.registry.workflow_registry import WorkflowRegistry
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore


@pytest.fixture()
def sec_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth_rate_limiter.reset()
    user_store = UserStore(database_path=str(tmp_path / "users.db"))
    workflow_store = WorkflowStore(database_path=str(tmp_path / "workflows.db"))
    registry = WorkflowRegistry()
    workflow_service = WorkflowService(
        intent_service=IntentService(provider=RuleBasedIntentProvider()),
        registry=registry,
        permission_manager=PermissionManager(registry=registry),
        store=workflow_store,
    )

    monkeypatch.setattr(auth_dependencies, "user_store", user_store)
    monkeypatch.setattr(workflows_api, "store", workflow_store)
    monkeypatch.setattr(workflows_api, "workflow_service", workflow_service)

    client = TestClient(app)
    client.post(
        "/api/auth/register",
        json={"email": "sec@example.com", "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/auth/login",
        json={"email": "sec@example.com", "password": "StrongPassword123!"},
    ).json()["access_token"]
    return client, {"Authorization": f"Bearer {tok}"}


def test_security_headers_and_cors_policy(sec_client) -> None:
    client, _ = sec_client

    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.headers["x-content-type-options"] == "nosniff"
    assert health.headers["x-frame-options"] == "DENY"
    assert health.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert health.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in health.headers["content-security-policy"]

    mock_page = client.get("/mock-operations/")
    assert mock_page.status_code == 200
    assert mock_page.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in mock_page.headers["content-security-policy"]
    assert "unsafe-inline" not in mock_page.headers["content-security-policy"]

    # Allowed CORS origin vs disallowed origin
    ok_cors = client.options(
        "/api/health",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert ok_cors.headers.get("access-control-allow-origin") == "http://localhost:5173"

    bad_cors = client.options(
        "/api/health",
        headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in bad_cors.headers


def test_production_mode_disables_debug_and_docs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEBINTENTOS_ENV", "production")
    monkeypatch.setenv("WEBINTENTOS_DEBUG", "true")
    monkeypatch.delenv("WEBINTENTOS_ENABLE_DOCS", raising=False)

    prod_app = create_app()
    assert prod_app.debug is False
    prod_client = TestClient(prod_app)

    assert prod_client.get("/docs").status_code == 404
    assert prod_client.get("/redoc").status_code == 404
    assert prod_client.get("/openapi.json").status_code == 404


def test_xss_and_input_sanitization(sec_client) -> None:
    client, headers = sec_client

    xss_payloads = [
        "Investigate failed payments <script>alert(1)</script> in November 2026.",
        "Investigate failed payments javascript:alert(1) in November 2026.",
        "Investigate failed payments <img src=x onerror=alert(1)> in November 2026.",
        "Investigate failed payments \x00 in November 2026.",
    ]
    for payload in xss_payloads:
        assert (
            client.post("/api/workflows/preview", json={"prompt": payload}, headers=headers).status_code
            == 422
        )
        assert (
            client.post("/api/intents/parse", json={"prompt": payload}, headers=headers).status_code
            == 422
        )

    # Create valid workflow, test XSS rejection in rejection reason & template name
    wf = client.post(
        "/api/workflows/preview",
        json={"prompt": "Investigate failed payments in November 2026."},
        headers=headers,
    ).json()

    assert (
        client.post(
            f"/api/workflows/{wf['workflow_id']}/reject",
            json={"reason": "<script>alert(1)</script>"},
            headers=headers,
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/templates",
            json={"workflow_id": wf["workflow_id"], "name": "<iframe src=x>"},
            headers=headers,
        ).status_code
        == 422
    )


def test_api_rate_limiting_on_workflows_and_executions(
    sec_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, headers = sec_client
    monkeypatch.setenv("WORKFLOW_RATE_LIMIT", "2")
    monkeypatch.setenv("EXECUTION_RATE_LIMIT", "1")

    for _ in range(2):
        r = client.post(
            "/api/workflows/preview",
            json={"prompt": "Investigate failed payments in November 2026."},
            headers=headers,
        )
        assert r.status_code == 200

    blocked_wf = client.post(
        "/api/workflows/preview",
        json={"prompt": "Investigate failed payments in November 2026."},
        headers=headers,
    )
    assert blocked_wf.status_code == 429
    assert "Retry-After" in blocked_wf.headers

    # Execution rate limit
    assert client.post("/api/executions/nonexistent", headers=headers).status_code == 404
    blocked_exec = client.post("/api/executions/nonexistent", headers=headers)
    assert blocked_exec.status_code == 429
