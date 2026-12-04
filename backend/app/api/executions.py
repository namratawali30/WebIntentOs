from fastapi import APIRouter, HTTPException

from app.automation.browser_manager import BrowserManager
from app.automation.navigation import BrowserNavigation
from app.core.workflow_service import WorkflowService
from app.execution.action_handlers import ActionHandlers
from app.execution.execution_engine import ExecutionEngine
from app.execution.execution_logger import ExecutionLogger
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.execution import ExecutionRecord
from app.storage.execution_store import ExecutionStore

from app.api.workflows import workflow_service


router = APIRouter(
    prefix="/api/executions",
    tags=["Browser Execution"],
)


registry = workflow_service.registry
permission_manager = workflow_service.permission_manager

browser_manager = BrowserManager()
navigation = BrowserNavigation()
action_handlers = ActionHandlers()
execution_logger = ExecutionLogger()
execution_store = ExecutionStore()

execution_engine = ExecutionEngine(
    registry=registry,
    permission_manager=permission_manager,
    browser_manager=browser_manager,
    navigation=navigation,
    action_handlers=action_handlers,
    logger=execution_logger,
    store=execution_store,
)


@router.post(
    "/{workflow_id}",
    response_model=ExecutionRecord,
)
async def execute_workflow(
    workflow_id: str,
) -> ExecutionRecord:

    try:
        workflow = workflow_service.get_workflow(
            workflow_id
        )

        return await execution_engine.execute(workflow)

    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc


@router.get(
    "/record/{execution_id}",
    response_model=ExecutionRecord,
)
def get_execution(
    execution_id: str,
) -> ExecutionRecord:

    record = execution_store.get(execution_id)

    if record is None:
        raise HTTPException(
            status_code=404,
            detail="Execution record not found.",
        )

    return record


@router.get(
    "/workflow/{workflow_id}",
    response_model=list[ExecutionRecord],
)
def get_workflow_executions(
    workflow_id: str,
) -> list[ExecutionRecord]:

    try:
        workflow_service.get_workflow(workflow_id)

    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    return execution_store.list_by_workflow(
        workflow_id
    )