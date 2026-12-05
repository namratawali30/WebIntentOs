from fastapi import APIRouter, Depends, HTTPException, Query

from app.api import integrations as integrations_api
from app.api import workflows as workflows_api
from app.automation.browser_manager import BrowserManager
from app.automation.navigation import BrowserNavigation
from app.core.auth_dependencies import get_current_user
from app.core.parameter_validator import ParameterValidationError
from app.core.rate_limiter import enforce_rate_limit
from app.execution.action_handlers import ActionHandlers
from app.execution.execution_engine import ExecutionEngine
from app.execution.execution_logger import ExecutionLogger
from app.schemas.execution import ExecutionRecord
from app.schemas.governance import ReconciliationRecord, ReconciliationStatus
from app.schemas.user import AuthenticatedUser
from app.storage.execution_store import ExecutionStore


router = APIRouter(
    prefix="/api/executions",
    tags=["Browser Execution"],
)

registry = workflows_api.workflow_service.registry
permission_manager = workflows_api.workflow_service.permission_manager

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
    platform_store=integrations_api.platform_store,
    vault_service=integrations_api.vault_service,
    workflow_store=workflows_api.store,
)


@router.get(
    "/reconciliations",
    response_model=list[ReconciliationRecord],
)
def list_reconciliations(
    status: ReconciliationStatus | None = Query(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[ReconciliationRecord]:
    p_store = execution_engine.platform_store or integrations_api.platform_store
    return p_store.list_reconciliations_by_owner(current_user.user_id, status=status)


@router.post(
    "/reconciliations/{reconciliation_id}/reconcile",
    response_model=ReconciliationRecord,
)
def reconcile_execution(
    reconciliation_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ReconciliationRecord:
    service = execution_engine.reconciliation_service
    if service is None:
        raise HTTPException(status_code=500, detail="Reconciliation service is unavailable.")
    try:
        return service.reconcile_with_provider(
            reconciliation_id=reconciliation_id,
            owner_id=current_user.user_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post(
    "/{workflow_id}",
    response_model=ExecutionRecord,
)
async def execute_workflow(
    workflow_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ExecutionRecord:
    enforce_rate_limit(
        f"executions:{current_user.user_id}",
        "EXECUTION_RATE_LIMIT",
        default_limit=20,
    )
    try:
        workflow = workflows_api.workflow_service.get_workflow(
            workflow_id,
            current_user.user_id,
        )

        return await execution_engine.execute(workflow)

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Workflow not found.",
        ) from None

    except PermissionError as exc:
        raise HTTPException(
            status_code=403,
            detail=str(exc),
        ) from exc

    except ParameterValidationError as exc:
        raise HTTPException(
            status_code=422,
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
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ExecutionRecord:
    record = execution_store.get(execution_id)

    if record is None:
        raise HTTPException(
            status_code=404,
            detail="Execution record not found.",
        )

    try:
        workflows_api.workflow_service.get_workflow(
            record.workflow_id,
            current_user.user_id,
        )
    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Execution record not found.",
        ) from None

    return record


@router.get(
    "/workflow/{workflow_id}",
    response_model=list[ExecutionRecord],
)
def get_workflow_executions(
    workflow_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[ExecutionRecord]:
    try:
        workflows_api.workflow_service.get_workflow(
            workflow_id,
            current_user.user_id,
        )
    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Workflow not found.",
        ) from None

    return execution_store.list_by_workflow(workflow_id)