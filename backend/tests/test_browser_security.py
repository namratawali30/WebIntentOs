import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from playwright.async_api import (
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
)

from app.automation.browser_manager import BrowserManager
from app.automation.dom_inspector import DOMInspector
from app.automation.navigation import BrowserNavigation
from app.core.permission_manager import PermissionManager
from app.execution.action_handlers import ActionHandlers
from app.execution.execution_engine import ExecutionEngine
from app.execution.execution_logger import ExecutionLogger
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.execution import ExecutionStatus
from app.schemas.intent import IntentParameters, IntentType, WorkflowStep
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.storage.execution_store import ExecutionStore


def test_browser_manager_url_allowlist() -> None:
    manager = BrowserManager("http://127.0.0.1:8000/mock-operations/")

    assert manager.is_url_allowed("http://127.0.0.1:8000/mock-operations/") is True
    assert manager.is_url_allowed("http://127.0.0.1:8000/mock-operations/index.html") is True

    disallowed = [
        "https://example.com/",
        "http://127.0.0.1:8000/api/auth/me",
        "http://127.0.0.1:8000/docs",
        "http://127.0.0.1:5173/",
        "http://localhost:8000/mock-operations/",
        "http://169.254.169.254/latest/meta-data/",
        "http://192.168.1.1/",
        "http://10.0.0.1/",
        "file:///C:/Windows/win.ini",
        "data:text/html,<script>alert(1)</script>",
        "javascript:alert(1)",
    ]
    for url in disallowed:
        assert manager.is_url_allowed(url) is False, f"Should disallow {url}"


def test_navigation_rejects_untrusted_redirects() -> None:
    nav = BrowserNavigation("http://127.0.0.1:8000/mock-operations/")

    with pytest.raises(ValueError):
        nav.validate_destination("http://127.0.0.1:8000/api/health")

    with pytest.raises(ValueError):
        nav.validate_destination("http://user:pass@127.0.0.1:8000/mock-operations/")

    async def run_redirect_test() -> None:
        fake_page = MagicMock()
        fake_response = MagicMock()
        fake_response.ok = True
        fake_response.url = "http://127.0.0.1:8000/api/workflows/"
        fake_page.url = "http://127.0.0.1:8000/api/workflows/"
        fake_page.goto = AsyncMock(return_value=fake_response)

        with pytest.raises(RuntimeError, match="untrusted destination"):
            await nav.open_dashboard(fake_page)

    asyncio.run(run_redirect_test())


def test_dom_inspector_and_action_handlers_security_checks() -> None:
    inspector = DOMInspector()
    handlers = ActionHandlers()

    async def run_checks() -> None:
        fake_page = MagicMock()
        with pytest.raises(ValueError, match="restricted to registered tables"):
            await inspector.read_table(fake_page, "users-table")

        with pytest.raises(ValueError, match="not permitted"):
            await handlers._require_selector(fake_page, "#arbitrary-input")

    asyncio.run(run_checks())

    with pytest.raises(ValueError, match="Invalid amount value"):
        handlers._amount_total([{"amount": "not-a-number"}])


def test_playwright_missing_selector_and_blocked_navigation() -> None:
    async def run_browser_checks() -> None:
        manager = BrowserManager()
        handlers = ActionHandlers()
        handlers.SELECTOR_TIMEOUT_MS = 300

        async with manager.session() as page:
            # Missing selector raises clean RuntimeError
            await page.set_content("<html><body><p>Empty</p></body></html>")
            with pytest.raises(RuntimeError, match="missing or unavailable"):
                await handlers.execute(
                    "filter_transactions",
                    page,
                    {"status": "failed"},
                )

            # Disallowed external navigation is aborted by context.route
            with pytest.raises(PlaywrightError):
                await page.goto("https://example.com/", timeout=3000)

    asyncio.run(run_browser_checks())


def _sample_approved_workflow(workflow_id: str) -> WorkflowRecord:
    now = datetime.now(timezone.utc)
    return WorkflowRecord(
        workflow_id=workflow_id,
        owner_id="user-1",
        intent=IntentType.PAYMENT_INVESTIGATION,
        description="Investigate failed payments",
        parameters=IntentParameters(status="failed"),
        steps=[
            WorkflowStep(
                action="filter_transactions",
                description="Filter",
                requires_approval=False,
            ),
            WorkflowStep(
                action="retrieve_failure_reasons",
                description="Reasons",
                requires_approval=False,
            ),
        ],
        confidence=0.95,
        status=WorkflowStatus.APPROVED,
        approval_message="Approved",
        created_at=now,
        updated_at=now,
    )


def test_execution_engine_handles_timeout_crash_and_partial_failure(tmp_path: Path) -> None:
    registry = WorkflowRegistry()
    permission_manager = PermissionManager(registry=registry)
    store = ExecutionStore(database_path=str(tmp_path / "executions.db"))
    handlers = ActionHandlers()
    navigation = BrowserNavigation()
    browser_manager = BrowserManager()

    class FakeSession:
        def __init__(self) -> None:
            self.closed = False

        async def __aenter__(self):
            return object()

        async def __aexit__(self, exc_type, exc, tb):
            self.closed = True
            return False

    # 1. Timeout error -> sanitized error, FAILED status, closed session
    session1 = FakeSession()
    browser_manager.session = lambda: session1
    navigation.open_dashboard = AsyncMock(side_effect=PlaywrightTimeoutError("internal stack trace secret"))

    engine = ExecutionEngine(
        registry=registry,
        permission_manager=permission_manager,
        browser_manager=browser_manager,
        navigation=navigation,
        action_handlers=handlers,
        logger=ExecutionLogger(),
        store=store,
    )

    rec1 = asyncio.run(engine.execute(_sample_approved_workflow("wf-timeout")))
    assert rec1.status == ExecutionStatus.FAILED
    assert rec1.finished_at is not None
    assert session1.closed is True
    assert rec1.error_message == "Browser operation timed out while interacting with the dashboard."
    assert "secret" not in rec1.error_message

    # 2. Browser crash + partial action failure -> first step preserved, no retry
    session2 = FakeSession()
    browser_manager.session = lambda: session2
    navigation.open_dashboard = AsyncMock(return_value=None)
    handlers.execute = AsyncMock(
        side_effect=[
            {"action": "filter_transactions", "record_count": 1},
            PlaywrightError("Target page, context or browser has been closed"),
        ]
    )

    rec2 = asyncio.run(engine.execute(_sample_approved_workflow("wf-crash")))
    assert rec2.status == ExecutionStatus.FAILED
    assert session2.closed is True
    assert len(rec2.results) == 1
    assert rec2.error_message == "Browser execution encountered an unexpected session error."

    # Retrying failed execution is still blocked
    with pytest.raises(ValueError, match="already has an execution record"):
        asyncio.run(engine.execute(_sample_approved_workflow("wf-crash")))
