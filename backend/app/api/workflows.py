import logging
from importlib import import_module

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.auth_dependencies import get_current_user
from app.core.intent_service import IntentService
from app.core.permission_manager import PermissionManager
from app.core.workflow_service import WorkflowService
from app.providers.rule_based import RuleBasedIntentProvider
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.intent import IntentParseRequest
from app.schemas.user import AuthenticatedUser
from app.schemas.workflow import (
    WorkflowDecisionRequest,
    WorkflowPreviewRequest,
    WorkflowRecord,
)


router = APIRouter(
    prefix="/api/workflows",
    tags=["Workflow Management"],
)

logger = logging.getLogger(__name__)

registry = WorkflowRegistry()
provider = RuleBasedIntentProvider()
intent_service = IntentService(provider=provider)
permission_manager = PermissionManager(registry=registry)
WorkflowStore = getattr(
    import_module("app.storage.workflow_store"),
    "WorkflowStore",
)
store = WorkflowStore()

workflow_service = WorkflowService(
    intent_service=intent_service,
    registry=registry,
    permission_manager=permission_manager,
    store=store,
)


@router.post("/preview", response_model=WorkflowRecord)
def create_workflow_preview(
    request: WorkflowPreviewRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowRecord:
    try:
        intent_request = IntentParseRequest(
            prompt=request.prompt
        )

        return workflow_service.create_preview(
            intent_request,
            owner_id=current_user.user_id,
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except Exception:
        logger.exception("Workflow preview creation failed.")
        raise HTTPException(
            status_code=500,
            detail="Unable to create workflow preview.",
        ) from None


@router.get("/{workflow_id}", response_model=WorkflowRecord)
def get_workflow(
    workflow_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowRecord:
    try:
        return workflow_service.get_workflow(
            workflow_id,
            current_user.user_id,
        )

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Workflow not found.",
        ) from None


@router.post(
    "/{workflow_id}/approve",
    response_model=WorkflowRecord,
)
def approve_workflow(
    workflow_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowRecord:
    try:
        return workflow_service.approve_workflow(
            workflow_id,
            current_user.user_id,
        )

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Workflow not found.",
        ) from None

    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc


@router.post(
    "/{workflow_id}/reject",
    response_model=WorkflowRecord,
)
def reject_workflow(
    workflow_id: str,
    request: WorkflowDecisionRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowRecord:
    try:
        return workflow_service.reject_workflow(
            workflow_id,
            current_user.user_id,
            request.reason,
        )

    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Workflow not found.",
        ) from None

    except ValueError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc


@router.get("/", response_model=list[WorkflowRecord])
def get_workflow_history(
    limit: int = Query(default=50, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[WorkflowRecord]:
    return workflow_service.get_history(
        owner_id=current_user.user_id,
        limit=limit,
    )