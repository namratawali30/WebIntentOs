from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app.api import analytics as analytics_api
from app.api import executions as executions_api
from app.api import templates as templates_api
from app.api import workflows as workflows_api
from app.automation.browser_manager import BrowserManager
from app.automation.navigation import BrowserNavigation
from app.core import auth_dependencies
from app.core.intent_service import IntentService
from app.core.permission_manager import PermissionManager
from app.core.rate_limiter import auth_rate_limiter
from app.core.workflow_service import WorkflowService
from app.execution.action_handlers import ActionHandlers
from app.execution.execution_engine import ExecutionEngine
from app.execution.execution_logger import ExecutionLogger
from app.main import app
from app.providers.rule_based import RuleBasedIntentProvider
from app.registry.workflow_registry import RiskLevel, WorkflowRegistry
from app.schemas.execution import ExecutionRecord, ExecutionStatus
from app.schemas.intent import IntentParameters, IntentParseRequest, IntentType, WorkflowStep
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.storage.execution_store import ExecutionStore
from app.storage.template_store import TemplateStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore


@pytest.fixture()
def hackathon_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    auth_rate_limiter.reset()

    user_store = UserStore(database_path=str(tmp_path / "users.db"))
    workflow_store = WorkflowStore(database_path=str(tmp_path / "workflows.db"))
    execution_store = ExecutionStore(database_path=str(tmp_path / "executions.db"))
    template_store = TemplateStore(database_path=str(tmp_path / "templates.db"))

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
    monkeypatch.setattr(templates_api, "template_store", template_store)

    return {
        "client": TestClient(app),
        "workflow_store": workflow_store,
        "execution_store": execution_store,
        "template_store": template_store,
        "execution_engine": execution_engine,
    }


def _register_and_login(client: TestClient, email: str) -> str:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert reg.status_code == 201
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    return login.json()["access_token"]


def test_nlp_synonyms_relative_ranges_and_disallowed_mutations() -> None:
    provider = RuleBasedIntentProvider()
    today = RuleBasedIntentProvider._today()

    # Synonyms & last 7 days
    res = provider.parse(
        IntentParseRequest(prompt="Check bounced charges from last 7 days.")
    )
    assert res.intent == IntentType.PAYMENT_INVESTIGATION
    assert res.parameters.status == "failed"
    assert res.parameters.date_from == today - timedelta(days=6)
    assert res.parameters.date_to == today

    # Last month
    last_month = provider.parse(
        IntentParseRequest(prompt="Summarize late orders from last month.")
    )
    assert last_month.intent == IntentType.ORDER_MANAGEMENT
    assert last_month.parameters.order_status == "delayed"
    assert last_month.parameters.date_from is not None
    assert last_month.parameters.date_to is not None

    # Disallowed financial mutation
    refund = provider.parse(
        IntentParseRequest(prompt="Issue a refund for failed payments in November 2026.")
    )
    assert refund.intent == IntentType.UNSUPPORTED
    assert refund.steps == []


def test_clarification_flow_for_missing_and_ambiguous_dates(hackathon_client) -> None:
    client: TestClient = hackathon_client["client"]
    token = _register_and_login(client, "clarify@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    missing = client.post(
        "/api/workflows/preview",
        json={"prompt": "Investigate failed payments and prepare an operational summary."},
        headers=headers,
    )
    assert missing.status_code == 422
    detail = missing.json()["detail"]
    assert detail["code"] == "clarification_required"
    assert detail["exception_type"] == "missing_date_range"
    assert len(detail["suggested_options"]) >= 3

    ambiguous = client.post(
        "/api/workflows/preview",
        json={"prompt": "Show orders in November."},
        headers=headers,
    )
    assert ambiguous.status_code == 422
    assert ambiguous.json()["detail"]["code"] == "clarification_required"
    assert ambiguous.json()["detail"]["exception_type"] == "ambiguous_date"


def test_explanation_risk_tiers_templates_and_analytics(
    hackathon_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client: TestClient = hackathon_client["client"]
    engine: ExecutionEngine = hackathon_client["execution_engine"]
    token_a = _register_and_login(client, "ops.a@example.com")
    token_b = _register_and_login(client, "ops.b@example.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Read-only vs low-risk workflow explanation
    ro_preview = client.post(
        "/api/workflows/preview",
        json={"prompt": "Investigate failed payments in November 2026."},
        headers=headers_a,
    )
    assert ro_preview.status_code == 200
    ro_data = ro_preview.json()
    assert ro_data["explanation"]["risk_level"] == RiskLevel.READ_ONLY.value
    assert len(ro_data["explanation"]["security_boundaries"]) >= 3

    report_preview = client.post(
        "/api/workflows/preview",
        json={
            "prompt": (
                "Investigate failed payments from November 2026, identify the failure "
                "reasons, and prepare an operational summary."
            )
        },
        headers=headers_a,
    )
    assert report_preview.status_code == 200
    wf_id = report_preview.json()["workflow_id"]
    assert report_preview.json()["explanation"]["risk_level"] == RiskLevel.LOW_RISK.value

    # Approve and execute with mocked browser yielding evidence
    assert client.post(f"/api/workflows/{wf_id}/approve", headers=headers_a).status_code == 200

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
        AsyncMock(
            side_effect=[
                {
                    "action": "filter_transactions",
                    "record_count": 2,
                    "records": [
                        {"transaction id": "TXN1003", "amount": "3200", "status": "failed"},
                        {"transaction id": "TXN1005", "amount": "1200", "status": "failed"},
                    ],
                },
                {
                    "action": "retrieve_failure_reasons",
                    "record_count": 2,
                    "failure_reasons": [
                        {"transaction_id": "TXN1003", "failure_reason": "Bank declined transaction"},
                        {"transaction_id": "TXN1005", "failure_reason": "Payment gateway timeout"},
                    ],
                },
                {
                    "action": "generate_payment_report",
                    "total_transactions": 2,
                    "total_amount": 4400.0,
                    "status_summary": {"failed": 2},
                    "date_from": "2026-11-01",
                    "date_to": "2026-11-30",
                },
            ]
        ),
    )

    exec_resp = client.post(f"/api/executions/{wf_id}", headers=headers_a)
    assert exec_resp.status_code == 200
    exec_body = exec_resp.json()
    assert exec_body["evidence"]["source_records_count"] == 2
    assert len(exec_body["evidence"]["source_records"]) == 2
    assert len(exec_body["evidence"]["step_evidence"]) == 3

    # Save as template & verify cross-user isolation
    tpl = client.post(
        "/api/templates",
        json={"workflow_id": wf_id, "name": "Monthly Failed Payment Triage"},
        headers=headers_a,
    )
    assert tpl.status_code == 201
    tpl_id = tpl.json()["template_id"]
    assert client.get("/api/templates", headers=headers_b).json() == []
    assert (
        client.post(
            f"/api/templates/{tpl_id}/instantiate",
            json={"date_from": "2026-12-01", "date_to": "2026-12-31"},
            headers=headers_b,
        ).status_code
        == 404
    )

    # Instantiate template for December 2026
    inst = client.post(
        f"/api/templates/{tpl_id}/instantiate",
        json={"date_from": "2026-12-01", "date_to": "2026-12-31"},
        headers=headers_a,
    )
    assert inst.status_code == 200
    assert inst.json()["status"] == "pending_approval"
    assert inst.json()["parameters"]["date_from"] == "2026-12-01"
    assert inst.json()["parameters"]["date_to"] == "2026-12-31"

    # Analytics summary strictly reflects measured data
    analytics = client.get("/api/analytics/summary", headers=headers_a)
    assert analytics.status_code == 200
    summary = analytics.json()
    assert summary["total_workflows"] == 3
    assert summary["total_executions"] == 1
    assert summary["completed_executions"] == 1
    assert summary["success_rate_percent"] == 100.0
    assert summary["total_records_processed"] == 2
    assert summary["templates_count"] == 1
    assert summary["estimated_manual_steps_avoided"] == 15


def test_legacy_execution_record_compatibility() -> None:
    legacy = ExecutionRecord.model_validate(
        {
            "execution_id": "ex-1",
            "workflow_id": "wf-1",
            "status": "completed",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "finished_at": datetime.now(timezone.utc).isoformat(),
            "results": [],
            "logs": [],
            "error_message": None,
        }
    )
    assert legacy.evidence is None
    assert legacy.exception_type is None
