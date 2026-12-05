import asyncio
from datetime import datetime, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import auth as auth_api
from app.api import executions as executions_api
from app.api import workflows as workflows_api
from app.automation.browser_manager import BrowserManager
from app.automation.navigation import BrowserNavigation
from app.core import auth_dependencies
from app.core.parameter_validator import ParameterValidationError
from app.core.permission_manager import PermissionManager
from app.core.workflow_service import WorkflowService
from app.execution.action_handlers import ActionHandlers
from app.execution.execution_engine import ExecutionEngine
from app.execution.execution_logger import ExecutionLogger
from app.main import app
from app.providers.rule_based import RuleBasedIntentProvider
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.execution import ExecutionStatus
from app.schemas.intent import IntentParameters, IntentType, WorkflowStep
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.storage.execution_store import ExecutionStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore
from app.core.intent_service import IntentService


@pytest.fixture()
def isolated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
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

    from app.core.rate_limiter import auth_rate_limiter
    auth_rate_limiter.reset()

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
        "workflow_service": workflow_service,
        "execution_engine": execution_engine,
    }


def _register_and_login(client: TestClient, email: str, password: str = "StrongPassword123!") -> str:
    reg = client.post("/api/auth/register", json={"email": email, "password": password})
    assert reg.status_code == 201
    login = client.post("/api/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    return login.json()["access_token"]


def test_execution_api_error_mapping_and_invalid_params_before_reservation(isolated_app) -> None:
    client: TestClient = isolated_app["client"]
    workflow_store: WorkflowStore = isolated_app["workflow_store"]
    execution_store: ExecutionStore = isolated_app["execution_store"]

    token_a = _register_and_login(client, "usera@example.com")
    token_b = _register_and_login(client, "userb@example.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Create preview -> approve
    preview = client.post(
        "/api/workflows/preview",
        json={"prompt": "Investigate failed payments from 1 November 2026 to 15 November 2026."},
        headers=headers_a,
    )
    assert preview.status_code == 200
    wf_id = preview.json()["workflow_id"]

    # Pending workflow cannot execute (409)
    pending_exec = client.post(f"/api/executions/{wf_id}", headers=headers_a)
    assert pending_exec.status_code == 409

    # User B cannot access/approve/execute User A's workflow (404)
    assert client.get(f"/api/workflows/{wf_id}", headers=headers_b).status_code == 404
    assert client.post(f"/api/workflows/{wf_id}/approve", headers=headers_b).status_code == 404
    assert client.post(f"/api/executions/{wf_id}", headers=headers_b).status_code == 404

    # Tamper stored workflow with invalid status to verify pre-reservation validation -> 422
    me_a = client.get("/api/auth/me", headers=headers_a).json()["user_id"]
    now = datetime.now(timezone.utc)
    bad_wf = WorkflowRecord(
        workflow_id="wf-bad-params",
        owner_id=me_a,
        intent=IntentType.PAYMENT_INVESTIGATION,
        description="Bad status",
        parameters=IntentParameters(status="refunded"),
        steps=[WorkflowStep(action="filter_transactions", description="Filter", requires_approval=False)],
        confidence=0.9,
        status=WorkflowStatus.APPROVED,
        approval_message="Approve",
        created_at=now,
        updated_at=now,
    )
    workflow_store.save(bad_wf)

    bad_resp = client.post("/api/executions/wf-bad-params", headers=headers_a)
    assert bad_resp.status_code == 422
    # Must NOT have reserved an execution record
    assert execution_store.list_by_workflow("wf-bad-params") == []


def test_execution_api_duplicate_execution_blocked(isolated_app, monkeypatch: pytest.MonkeyPatch) -> None:
    client: TestClient = isolated_app["client"]
    engine: ExecutionEngine = isolated_app["execution_engine"]
    token = _register_and_login(client, "dup@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    preview = client.post(
        "/api/workflows/preview",
        json={"prompt": "Show delayed orders in December 2026."},
        headers=headers,
    )
    assert preview.status_code == 200
    wf_id = preview.json()["workflow_id"]
    assert client.post(f"/api/workflows/{wf_id}/approve", headers=headers).status_code == 200

    # Mock browser session & navigation & action handlers to test atomic reservation + 409 cleanly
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
        AsyncMock(return_value={"action": "ok", "record_count": 1}),
    )

    first = client.post(f"/api/executions/{wf_id}", headers=headers)
    assert first.status_code == 200
    assert first.json()["status"] == ExecutionStatus.COMPLETED.value

    second = client.post(f"/api/executions/{wf_id}", headers=headers)
    assert second.status_code == 409


@pytest.fixture()
def mock_dashboard_server():
    mock_dir = Path(__file__).resolve().parents[1] / "app" / "mock_site"

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(mock_dir), **kwargs)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}/index.html"
    finally:
        server.shutdown()
        server.server_close()


def test_playwright_date_filtering_and_reports(mock_dashboard_server: str) -> None:
    async def _launch_browser(playwright_instance):
        import os
        from glob import glob

        try:
            return await playwright_instance.chromium.launch(headless=True)
        except Exception:
            local_app_data = os.environ.get("LOCALAPPDATA", "")
            candidates = sorted(
                glob(
                    os.path.join(
                        local_app_data,
                        "ms-playwright",
                        "chromium-*",
                        "chrome-win64",
                        "chrome.exe",
                    )
                ),
                reverse=True,
            )
            if candidates:
                return await playwright_instance.chromium.launch(
                    headless=True,
                    executable_path=candidates[0],
                )
            raise

    async def run_browser_checks() -> None:
        from playwright.async_api import async_playwright

        handlers = ActionHandlers()
        async with async_playwright() as p:
            browser = await _launch_browser(p)
            page = await browser.new_page()
            try:
                await page.goto(mock_dashboard_server, wait_until="domcontentloaded")

                # 1. Failed transactions in 2026-11-01..2026-11-15 -> only TXN1003
                tx_failed = await handlers.execute(
                    "filter_transactions",
                    page,
                    {"status": "failed", "date_from": "2026-11-01", "date_to": "2026-11-15"},
                )
                assert tx_failed["record_count"] == 1
                assert tx_failed["records"][0]["transaction id"] == "TXN1003"

                # 2. Failure reasons preserve date range -> only TXN1003
                failures = await handlers.execute(
                    "retrieve_failure_reasons",
                    page,
                    {"status": "failed", "date_from": "2026-11-01", "date_to": "2026-11-15"},
                )
                assert failures["record_count"] == 1
                assert failures["failure_reasons"][0]["transaction_id"] == "TXN1003"
                assert "Bank declined" in failures["failure_reasons"][0]["failure_reason"]

                # 3. Payment report matches same filtered records (TXN1003 = 3200)
                pay_report = await handlers.execute(
                    "generate_payment_report",
                    page,
                    {"status": "failed", "date_from": "2026-11-01", "date_to": "2026-11-15"},
                )
                assert pay_report["total_transactions"] == 1
                assert pay_report["total_amount"] == 3200.0
                assert pay_report["status_summary"] == {"failed": 1}

                # 4. Successful & pending transactions in Nov 2026
                tx_succ = await handlers.execute(
                    "filter_transactions",
                    page,
                    {"status": "successful", "date_from": "2026-11-01", "date_to": "2026-11-30"},
                )
                assert [r["transaction id"] for r in tx_succ["records"]] == ["TXN1002"]

                tx_pend = await handlers.execute(
                    "filter_transactions",
                    page,
                    {"status": "pending", "date_from": "2026-11-01", "date_to": "2026-11-30"},
                )
                assert [r["transaction id"] for r in tx_pend["records"]] == ["TXN1004"]

                # 5. Orders filtering & summary in Dec 2026 (ORD2006 delayed 18000, ORD2007 completed 3200)
                ord_delayed = await handlers.execute(
                    "filter_orders",
                    page,
                    {"order_status": "delayed", "date_from": "2026-12-01", "date_to": "2026-12-31"},
                )
                assert [r["order id"] for r in ord_delayed["orders"]] == ["ORD2006"]

                ord_summary = await handlers.execute(
                    "summarize_orders",
                    page,
                    {"order_status": "all", "date_from": "2026-12-01", "date_to": "2026-12-31"},
                )
                assert ord_summary["total_orders"] == 2
                assert ord_summary["total_amount"] == 21200.0
                assert ord_summary["status_summary"] == {"delayed": 1, "completed": 1}

                # 6. Operational report in Nov 2026 (TXN1002,1003,1004,1005 = 4 txns, 7100; ORD2002,2003,2004,2005 = 4 orders, 19700)
                op_report = await handlers.execute(
                    "generate_operational_report",
                    page,
                    {"date_from": "2026-11-01", "date_to": "2026-11-30"},
                )
                assert op_report["report"]["transaction_count"] == 4
                assert op_report["report"]["order_count"] == 4
                assert op_report["report"]["failed_transaction_count"] == 2
                assert op_report["report"]["pending_order_count"] == 1
                assert op_report["report"]["transaction_amount"] == 7100.0
                assert op_report["report"]["order_amount"] == 19700.0

                # 7. Empty result set handling
                empty_tx = await handlers.execute(
                    "filter_transactions",
                    page,
                    {"status": "failed", "date_from": "2025-01-01", "date_to": "2025-01-31"},
                )
                assert empty_tx["record_count"] == 0
                assert empty_tx["records"] == []
            finally:
                await browser.close()

    asyncio.run(run_browser_checks())


def test_concurrent_execution_requests_return_200_and_409(
    isolated_app, monkeypatch: pytest.MonkeyPatch
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    client: TestClient = isolated_app["client"]
    engine: ExecutionEngine = isolated_app["execution_engine"]
    token = _register_and_login(client, "concurrent@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    preview = client.post(
        "/api/workflows/preview",
        json={"prompt": "Investigate failed payments in November 2026."},
        headers=headers,
    )
    assert preview.status_code == 200
    wf_id = preview.json()["workflow_id"]
    assert client.post(f"/api/workflows/{wf_id}/approve", headers=headers).status_code == 200

    class FakeSession:
        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, tb):
            return False

    async def slow_execute(*args, **kwargs):
        await asyncio.sleep(0.2)
        return {"action": "ok", "record_count": 1}

    monkeypatch.setattr(engine.browser_manager, "session", lambda: FakeSession())
    monkeypatch.setattr(engine.navigation, "open_dashboard", AsyncMock(return_value=None))
    monkeypatch.setattr(engine.action_handlers, "execute", slow_execute)

    def send_exec() -> int:
        return client.post(f"/api/executions/{wf_id}", headers=headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: send_exec(), range(2)))

    assert sorted(statuses) == [200, 409]
