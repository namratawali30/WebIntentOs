import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

import pytest


BACKEND_DIR = Path(__file__).resolve().parents[1]
FRONTEND_DIR = BACKEND_DIR.parent / "frontend"
PYTHON_EXE = sys.executable


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_http(url: str, proc: subprocess.Popen[bytes] | None = None, timeout_seconds: int = 30) -> None:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            out = proc.stdout.read().decode("utf-8", errors="replace") if proc.stdout else ""
            err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
            raise RuntimeError(
                f"Process exited early (code {proc.returncode}) before serving {url}.\n"
                f"stdout: {out}\nstderr: {err}"
            )
        try:
            with urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError(f"Service did not become ready at {url}")


@pytest.fixture()
def fullstack_servers():
    backend_port = _free_port()
    frontend_port = _free_port()
    dashboard_url = f"http://127.0.0.1:{backend_port}/mock-operations/"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        launcher = Path(tmp) / "run_e2e_backend.py"
        launcher.write_text(
            f"""
import os
import sys
sys.path.insert(0, {str(BACKEND_DIR)!r})
os.environ["WEBINTENTOS_DASHBOARD_URL"] = {dashboard_url!r}
os.environ["WEBINTENTOS_CORS_ORIGINS"] = f"http://localhost:{frontend_port},http://127.0.0.1:{frontend_port}"

from pathlib import Path
import uvicorn
from app.api import (
    analytics as analytics_api,
    executions as executions_api,
    mock_ops as mock_ops_api,
    templates as templates_api,
    workflows as workflows_api,
)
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
from app.registry.workflow_registry import WorkflowRegistry
from app.storage.execution_store import ExecutionStore
from app.storage.template_store import TemplateStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore

auth_rate_limiter.reset()
tmp_dir = Path({tmp!r})
user_store = UserStore(database_path=str(tmp_dir / "users.db"))
workflow_store = WorkflowStore(database_path=str(tmp_dir / "workflows.db"))
execution_store = ExecutionStore(database_path=str(tmp_dir / "executions.db"))
template_store = TemplateStore(database_path=str(tmp_dir / "templates.db"))
mock_ops_api.review_store = mock_ops_api.MockOpsReviewStore(
    database_path=str(tmp_dir / "mock_ops_reviews.db")
)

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
    browser_manager=BrowserManager(dashboard_url={dashboard_url!r}),
    navigation=BrowserNavigation(dashboard_url={dashboard_url!r}),
    action_handlers=ActionHandlers(),
    logger=ExecutionLogger(),
    store=execution_store,
)

auth_dependencies.user_store = user_store
workflows_api.store = workflow_store
workflows_api.workflow_service = workflow_service
executions_api.execution_store = execution_store
executions_api.execution_engine = execution_engine
templates_api.template_store = template_store

uvicorn.run(app, host="127.0.0.1", port={backend_port}, log_level="warning")
""",
            encoding="utf-8",
        )

        backend_env = os.environ.copy()
        backend_env["WEBINTENTOS_CORS_ORIGINS"] = (
            f"http://localhost:{frontend_port},http://127.0.0.1:{frontend_port}"
        )
        backend_env["WEBINTENTOS_DASHBOARD_URL"] = dashboard_url

        frontend_env = os.environ.copy()
        frontend_env["VITE_API_BASE_URL"] = f"http://127.0.0.1:{backend_port}/api"

        backend_proc = subprocess.Popen(
            [PYTHON_EXE, str(launcher)],
            cwd=str(BACKEND_DIR),
            env=backend_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        vite_cli = FRONTEND_DIR / "node_modules" / "vite" / "bin" / "vite.js"
        if vite_cli.exists():
            frontend_cmd = [
                "node",
                str(vite_cli),
                "--host",
                "127.0.0.1",
                "--port",
                str(frontend_port),
                "--bypass-lock",
            ]
        else:
            frontend_cmd = [
                "npm.cmd" if os.name == "nt" else "npm",
                "run",
                "dev",
                "--",
                "--host",
                "127.0.0.1",
                "--port",
                str(frontend_port),
                "--bypass-lock",
            ]

        frontend_proc = subprocess.Popen(
            frontend_cmd,
            cwd=str(FRONTEND_DIR),
            env=frontend_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        try:
            _wait_for_http(f"http://127.0.0.1:{backend_port}/api/health", proc=backend_proc)
            _wait_for_http(f"http://127.0.0.1:{frontend_port}/", proc=frontend_proc)
            yield f"http://127.0.0.1:{frontend_port}/"
        finally:
            for proc in (frontend_proc, backend_proc):
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


def test_end_to_end_hackathon_demo_flow(fullstack_servers: str) -> None:
    async def run_e2e() -> None:
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page()
            try:
                await page.goto(fullstack_servers, wait_until="domcontentloaded")

                # Register operator
                await page.get_by_role("tab", name="Register").click()
                await page.locator("#auth-email").fill("demo.analyst@example.com")
                await page.locator("#auth-password").fill("StrongDemoPassword123!")
                await page.get_by_role("button", name="Create account").click()

                await page.get_by_role("heading", name="Operations workspace").wait_for(state="visible")

                # Act 1: Missing date range triggers Intelligent Exception Management clarification
                await page.locator("textarea").fill(
                    "Investigate failed payments, identify the failure reasons, and prepare an operational summary."
                )
                await page.get_by_role("button", name="Generate workflow").click()
                await page.locator(".clarification-card").wait_for(state="visible")
                assert "missing date range" in (await page.locator(".exception-badge").inner_text()).lower()

                # Resolve via 1-click November 2026 chip
                await page.get_by_role("button", name="November 2026").click()

                # Act 2: Explainable plan & risk-aware approval
                await page.locator("#workflow-review").wait_for(state="visible")
                review_text = await page.locator("#workflow-review").inner_text()
                assert "2026-11-01 to 2026-11-30" in review_text.lower()
                assert "low risk" in review_text.lower()
                assert "enforced security boundaries" in review_text.lower()

                await page.get_by_role("button", name="Approve workflow").click()
                await page.get_by_role("button", name="Execute workflow").wait_for(state="visible")
                await page.get_by_role("button", name="Execute workflow").click()
                await page.get_by_role("button", name="Confirm and run").click()

                # Act 3: Evidence-backed execution + independent state verification
                await page.locator(".execution-result").wait_for(state="visible", timeout=30000)
                exec_text = await page.locator(".execution-result").inner_text()
                assert "TXN1003" in exec_text
                assert "TXN1005" in exec_text
                assert "Bank declined transaction" in exec_text
                assert "Payment gateway timeout" in exec_text
                assert "4400" in exec_text
                assert "Verification Passed" in exec_text

                # Act 4a: Save workflow as reusable template & instantiate for Dec 2026
                await page.get_by_role("button", name="Save as template").click()
                await page.locator(".inline-template-form input").fill("Monthly Failed Payment Triage")
                await page.locator(".inline-template-form").get_by_role("button", name="Save").click()
                await page.locator(".notice-message").wait_for(state="visible")

                await page.get_by_role("button", name="Workflow templates").click()
                await page.locator("#templates-section").wait_for(state="visible")
                assert "Monthly Failed Payment Triage" in await page.locator("#templates-section").inner_text()

                await page.get_by_role("button", name="Use template").first.click()
                await page.locator(".template-launch-form input[type='date']").nth(0).fill("2026-12-01")
                await page.locator(".template-launch-form input[type='date']").nth(1).fill("2026-12-31")
                await page.get_by_role("button", name="Create pending workflow").click()
                await page.locator("#workflow-review").wait_for(state="visible")
                assert "2026-12-01 to 2026-12-31" in await page.locator("#workflow-review").inner_text()

                # Act 4b: Verify real Operational Analytics view
                await page.get_by_role("button", name="Operational analytics").click()
                await page.locator("#analytics-section").wait_for(state="visible")
                analytics_text = await page.locator("#analytics-section").inner_text()
                assert "100%" in analytics_text
                assert "ESTIMATE" in analytics_text

                # Rejection & Sign out
                await page.get_by_role("button", name="Workflow builder").click()
                await page.locator("#rejection-reason").fill("Hold for shift lead")
                await page.get_by_role("button", name="Reject").click()
                await page.locator(".rejected-message").wait_for(state="visible")

                await page.get_by_role("button", name="Sign out").click()
                await page.get_by_role("heading", name="Sign in to continue").wait_for(state="visible")
            finally:
                await browser.close()

    asyncio.run(run_e2e())
