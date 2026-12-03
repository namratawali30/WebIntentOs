import logging

from fastapi import APIRouter, HTTPException, Query

from app.core.intent_service import IntentService
from app.core.permission_manager import PermissionManager
from app.core.workflow_service import WorkflowService
from app.providers.rule_based import RuleBasedIntentProvider
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.intent import IntentParseRequest
from app.schemas.workflow import (
    WorkflowDecisionRequest,
    WorkflowPreviewRequest,
    WorkflowRecord,
)
from app.storage.workflow_store import WorkflowStore


router = APIRouter(
    prefix="/api/workflows",
    tags=["Workflow Management"],
)

logger = logging.getLogger(__name__)


# Application dependencies.
registry = WorkflowRegistry()

provider = RuleBasedIntentProvider()

intent_service = IntentService(
    provider=provider,
)

permission_manager = PermissionManager(
    registry=registry,
)

store = WorkflowStore()

workflow_service = WorkflowService(
    intent_service=intent_service,
    registry=registry,
    permission_manager=permission_manager,
    store=store,
)


@router.post(
    "/preview",
    response_model=WorkflowRecord,
)
def create_workflow_preview(
    request: WorkflowPreviewRequest,
) -> WorkflowRecord:
    """Create and return a workflow preview for the submitted prompt."""

    try:
        intent_request = IntentParseRequest(
            prompt=request.prompt
        )

        return workflow_service.create_preview(
            intent_request
        )

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc
    # except Exception as exc:
    #     logger.exception("Workflow preview creation failed")

    #     raise HTTPException(
    #         status_code=500,
    #         detail="Unable to create workflow preview.",
    #     ) from exc
    except Exception as exc:
        import traceback

        traceback.print_exc()

        raise HTTPException(
            status_code=500,
            detail=str(exc),
        ) from exc
    
    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Unable to create workflow preview.",
        ) from exc
       
@router.get(
    "/{workflow_id}",
    response_model=WorkflowRecord,
)
def get_workflow(
    workflow_id: str,
) -> WorkflowRecord:

    try:
        return workflow_service.get_workflow(workflow_id)

    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@router.post(
    "/{workflow_id}/approve",
    response_model=WorkflowRecord,
)
def approve_workflow(
    workflow_id: str,
) -> WorkflowRecord:

    try:
        return workflow_service.approve_workflow(
            workflow_id
        )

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


@router.post(
    "/{workflow_id}/reject",
    response_model=WorkflowRecord,
)
def reject_workflow(
    workflow_id: str,
    request: WorkflowDecisionRequest,
) -> WorkflowRecord:

    try:
        return workflow_service.reject_workflow(
            workflow_id,
            request.reason,
        )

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
    "/",
    response_model=list[WorkflowRecord],
)
def get_workflow_history(
    limit: int = Query(default=50, ge=1, le=100),
) -> list[WorkflowRecord]:

    return workflow_service.get_history(limit)
