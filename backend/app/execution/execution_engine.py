from datetime import datetime, timezone
from uuid import uuid4

from playwright.async_api import Page

from app.automation.browser_manager import BrowserManager
from app.automation.navigation import BrowserNavigation
from app.execution.action_handlers import ActionHandlers
from app.execution.execution_logger import ExecutionLogger
from app.registry.workflow_registry import WorkflowRegistry
from app.core.permission_manager import PermissionManager
from app.schemas.execution import (
    ExecutionRecord,
    ExecutionStatus,
)
from app.schemas.workflow import (
    WorkflowRecord,
    WorkflowStatus,
)
from app.storage.execution_store import ExecutionStore


class ExecutionEngine:
    """Executes approved workflows using controlled Playwright sessions."""

    def __init__(
        self,
        registry: WorkflowRegistry,
        permission_manager: PermissionManager,
        browser_manager: BrowserManager,
        navigation: BrowserNavigation,
        action_handlers: ActionHandlers,
        logger: ExecutionLogger,
        store: ExecutionStore,
    ):
        self.registry = registry
        self.permission_manager = permission_manager
        self.browser_manager = browser_manager
        self.navigation = navigation
        self.action_handlers = action_handlers
        self.logger = logger
        self.store = store

    async def execute(
        self,
        workflow: WorkflowRecord,
    ) -> ExecutionRecord:

        if workflow.status != WorkflowStatus.APPROVED:
            raise ValueError(
                "Only approved workflows can be executed."
            )

        if not self.permission_manager.can_execute(workflow):
            raise ValueError(
                "Workflow failed permission validation."
            )

        # Validate every action before opening the browser.
        for step in workflow.steps:
            self.registry.get_action(step.action)

        record = ExecutionRecord(
            execution_id=str(uuid4()),
            workflow_id=workflow.workflow_id,
            status=ExecutionStatus.RUNNING,
            started_at=datetime.now(timezone.utc),
        )

        self.logger.add(
            record,
            "INFO",
            "execution",
            "Workflow execution started.",
        )

        self.store.save(record)

        try:
            async with self.browser_manager.session() as page:

                await self.navigation.open_dashboard(page)

                self.logger.add(
                    record,
                    "INFO",
                    "browser",
                    "Mock operations dashboard opened.",
                )

                for step in workflow.steps:

                    action_name = step.action

                    # Revalidate immediately before each action.
                    action_definition = self.registry.get_action(
                        action_name
                    )

                    self.logger.add(
                        record,
                        "INFO",
                        action_name,
                        f"Starting: {action_definition.description}",
                    )

                    result = await self.action_handlers.execute(
                        action_name=action_name,
                        page=page,
                        parameters=workflow.parameters,
                    )

                    record.results.append(result)

                    self.logger.add(
                        record,
                        "INFO",
                        action_name,
                        "Action completed successfully.",
                    )

                    # Persist after every successful action.
                    self.store.save(record)

            record.status = ExecutionStatus.COMPLETED

            self.logger.add(
                record,
                "INFO",
                "execution",
                "All workflow actions completed successfully.",
            )

        except Exception as exc:

            record.status = ExecutionStatus.FAILED
            record.error_message = str(exc)[:1000]

            self.logger.add(
                record,
                "ERROR",
                "execution",
                f"Execution failed: {str(exc)[:500]}",
            )

        finally:
            record.finished_at = datetime.now(timezone.utc)
            self.store.save(record)

        return record