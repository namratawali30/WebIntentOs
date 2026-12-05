import asyncio
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import subprocess
import sys
from threading import Thread
import time
from urllib.request import urlopen

import pytest
from fastapi.testclient import TestClient

from app.api import executions as executions_api
from app.api import mock_ops as mock_ops_api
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
from app.schemas.execution import ExecutionStatus
from app.schemas.intent import IntentParameters, IntentParseRequest, IntentType, WorkflowStep
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.storage.execution_store import ExecutionStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore


def test_customer_entity_and_latest_range_extraction() -> None:
    provider = RuleBasedIntentProvider()
    today = RuleBasedIntentProvider._today()

    rahul = provider.parse(
        IntentParseRequest(
            prompt="Search for the customer named Rahul and retrieve his order details."
        )
    )
    assert rahul.intent == IntentType.ORDER_MANAGEMENT
    assert rahul.parameters.customer == "Rahul"

    latest = provider.parse(
        IntentParseRequest(
            prompt="Create a report containing the latest transaction details."
        )
    )
    assert latest.intent == IntentType.PAYMENT_INVESTIGATION
    assert latest.parameters.date_from == today - timedelta(days=6)
    assert latest.parameters.date_to == today

    flag = provider.parse(
        IntentParseRequest(
            prompt="Flag transaction TXN1003 for review note: Escalated bank decline."
        )
    )
    assert flag.parameters.transaction_id == "TXN1003"
    assert flag.parameters.review_note == "Escalated bank decline"
    assert [s.action for s in flag.steps] == ["flag_transaction_for_review"]


def test_state_verification_failure_marks_execution_failed(tmp_path: Path) -> None:
    registry = WorkflowRegistry()
    perm = PermissionManager(registry)
    e_store = ExecutionStore(str(tmp_path / "executions.db"))
    handlers = ActionHandlers()
    navigation = BrowserNavigation()
    browser_manager = BrowserManager()

    # Serve a tampered HTML page whose #transaction-count lies ("Showing 99 transactions")
    bad_html = """<!DOCTYPE html><html><body>
      <div id="dashboard-message">Filter applied: failed</div>
      <select id="transaction-status"><option value="failed">Failed</option></select>
      <input id="transaction-customer" type="text" />
      <input id="transaction-date-from" type="date" />
      <input id="transaction-date-to" type="date" />
      <button id="filter-transactions" type="button">Apply</button>
      <table id="transactions-table">
        <thead><tr><th>Transaction ID</th><th>Status</th><th>Date</th></tr></thead>
        <tbody><tr><td>TXN1003</td><td>successful</td><td>2026-11-12</td></tr></tbody>
      </table>
      <span id="transaction-count">Showing 1 transactions</span>
    </body></html>"""

    async def run_tampered_verification():
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()

            class FakeSession:
                async def __aenter__(self):
                    await page.set_content(bad_html)
                    return page

                async def __aexit__(self, exc_type, exc, tb):
                    await browser.close()
                    return False

            browser_manager.session = lambda: FakeSession()

            async def fake_open(_page):
                return None

            navigation.open_dashboard = fake_open

            engine = ExecutionEngine(
                registry,
                perm,
                browser_manager,
                navigation,
                handlers,
                ExecutionLogger(),
                e_store,
            )

            now = datetime.now(timezone.utc)
            wf = WorkflowRecord(
                workflow_id="wf-verify-fail",
                owner_id="u-1",
                original_prompt="Find failed payments in November 2026.",
                intent=IntentType.PAYMENT_INVESTIGATION,
                description="Test verification",
                parameters=IntentParameters(
                    status="failed",
                    date_from="2026-11-01",
                    date_to="2026-11-30",
                ),
                steps=[
                    WorkflowStep(
                        action="filter_transactions",
                        description="Filter",
                        requires_approval=False,
                    )
                ],
                confidence=0.95,
                status=WorkflowStatus.APPROVED,
                approval_message="Approved",
                approved_by="u-1",
                approved_at=now,
                created_at=now,
                updated_at=now,
            )
            return await engine.execute(wf)

    rec = asyncio.run(run_tampered_verification())
    assert rec.status == ExecutionStatus.FAILED
    assert rec.exception_type == "state_verification_failed"
    assert rec.failed_step == "filter_transactions"
    assert rec.evidence is not None
    assert rec.evidence.verification is not None
    assert rec.evidence.verification.passed is False


def test_approval_ttl_and_audit_trail_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    auth_rate_limiter.reset()
    u_store = UserStore(str(tmp_path / "users.db"))
    w_store = WorkflowStore(str(tmp_path / "workflows.db"))
    e_store = ExecutionStore(str(tmp_path / "executions.db"))
    registry = WorkflowRegistry()
    perm = PermissionManager(registry)
    wf_svc = WorkflowService(
        IntentService(RuleBasedIntentProvider()), registry, perm, w_store
    )
    engine = ExecutionEngine(
        registry,
        perm,
        BrowserManager(),
        BrowserNavigation(),
        ActionHandlers(),
        ExecutionLogger(),
        e_store,
    )

    monkeypatch.setattr(auth_dependencies, "user_store", u_store)
    monkeypatch.setattr(workflows_api, "store", w_store)
    monkeypatch.setattr(workflows_api, "workflow_service", wf_svc)
    monkeypatch.setattr(executions_api, "execution_store", e_store)
    monkeypatch.setattr(executions_api, "execution_engine", engine)

    client = TestClient(app)
    client.post(
        "/api/auth/register",
        json={"email": "ttl@example.com", "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/auth/login",
        json={"email": "ttl@example.com", "password": "StrongPassword123!"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    prompt = "Search for the customer named Rahul and retrieve his order details."
    prev = client.post("/api/workflows/preview", json={"prompt": prompt}, headers=headers)
    assert prev.status_code == 200
    wf_id = prev.json()["workflow_id"]
    assert prev.json()["original_prompt"] == prompt

    app_resp = client.post(f"/api/workflows/{wf_id}/approve", headers=headers)
    assert app_resp.status_code == 200
    assert app_resp.json()["approved_at"] is not None
    assert app_resp.json()["approved_by"] is not None

    # Force expired approval
    me_id = client.get("/api/auth/me", headers=headers).json()["user_id"]
    stored = w_store.get_owned(wf_id, me_id)
    stored.approved_at = datetime.now(timezone.utc) - timedelta(minutes=120)
    w_store.save(stored)

    expired_exec = client.post(f"/api/executions/{wf_id}", headers=headers)
    assert expired_exec.status_code == 409
    assert "expired" in expired_exec.json()["detail"].lower()


def test_real_customer_search_and_persistent_write_flag_verification(tmp_path: Path) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])

    dashboard_url = f"http://127.0.0.1:{port}/mock-operations/"
    launcher = tmp_path / "run_write_test_server.py"
    backend_dir = Path(__file__).resolve().parents[1]
    launcher.write_text(
        f"""
import sys
sys.path.insert(0, {str(backend_dir)!r})
from pathlib import Path
import uvicorn
from app.api import mock_ops as mock_ops_api
from app.main import app

mock_ops_api.review_store = mock_ops_api.MockOpsReviewStore(
    database_path=str(Path({str(tmp_path)!r}) / "mock_ops_reviews.db")
)
uvicorn.run(app, host="127.0.0.1", port={port}, log_level="warning")
""",
        encoding="utf-8",
    )

    proc = subprocess.Popen(
        [sys.executable, str(launcher)],
        cwd=str(backend_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.3)

        registry = WorkflowRegistry()
        perm = PermissionManager(registry)
        e_store = ExecutionStore(str(tmp_path / "executions.db"))
        engine = ExecutionEngine(
            registry,
            perm,
            BrowserManager(dashboard_url=dashboard_url),
            BrowserNavigation(dashboard_url=dashboard_url),
            ActionHandlers(),
            ExecutionLogger(),
            e_store,
        )
        now = datetime.now(timezone.utc)

        # 1. Customer Rahul order lookup
        wf_rahul = WorkflowRecord(
            workflow_id="wf-rahul",
            owner_id="u-1",
            original_prompt="Search for the customer named Rahul and retrieve his order details.",
            intent=IntentType.ORDER_MANAGEMENT,
            description="Rahul orders",
            parameters=IntentParameters(customer="Rahul"),
            steps=[
                WorkflowStep(action="filter_orders", description="Filter orders", requires_approval=False),
                WorkflowStep(action="summarize_orders", description="Summarize orders", requires_approval=True),
            ],
            confidence=0.89,
            status=WorkflowStatus.APPROVED,
            approval_message="Approved",
            approved_by="u-1",
            approved_at=now,
            created_at=now,
            updated_at=now,
        )
        rec_rahul = asyncio.run(engine.execute(wf_rahul))
        assert rec_rahul.status == ExecutionStatus.COMPLETED
        assert rec_rahul.results[0]["record_count"] == 1
        assert rec_rahul.results[0]["orders"][0]["order id"] == "ORD2009"
        assert rec_rahul.results[0]["orders"][0]["customer"] == "Rahul"
        assert rec_rahul.evidence.verification.passed is True

        # 2. Controlled HIGH_IMPACT write action: flag TXN1003 + verify DOM badge
        wf_flag = WorkflowRecord(
            workflow_id="wf-flag",
            owner_id="u-1",
            original_prompt="Flag transaction TXN1003 for review note: Escalated bank decline.",
            intent=IntentType.PAYMENT_INVESTIGATION,
            description="Flag TXN1003",
            parameters=IntentParameters(
                transaction_id="TXN1003",
                review_note="Escalated bank decline",
            ),
            steps=[
                WorkflowStep(
                    action="flag_transaction_for_review",
                    description="Flag TXN1003",
                    requires_approval=True,
                ),
            ],
            confidence=0.95,
            status=WorkflowStatus.APPROVED,
            approval_message="Approved",
            approved_by="u-1",
            approved_at=now,
            created_at=now,
            updated_at=now,
        )
        assert perm.assess_risk(wf_flag) == RiskLevel.HIGH_IMPACT.value
        rec_flag = asyncio.run(engine.execute(wf_flag))
        assert rec_flag.status == ExecutionStatus.COMPLETED
        assert rec_flag.results[0]["review_status"] == "flagged"
        assert "escalated bank decline" in rec_flag.results[0]["verified_dom_badge"].lower()
        assert rec_flag.evidence.verification.passed is True
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
