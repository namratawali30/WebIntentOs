import logging
from importlib import import_module

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from pydantic import BaseModel, ConfigDict, Field

from app.api import integrations as integrations_api
from app.core import auth_dependencies
from app.core.auth_dependencies import get_current_user
from app.core.exception_manager import ClarificationRequiredError
from app.core.intent_service import IntentService
from app.core.permission_manager import PermissionManager
from app.core.rate_limiter import enforce_rate_limit
from app.core.workflow_service import WorkflowService
from app.planning.plan_validator import PlanValidationError
from app.planning.planner_service import (
    DynamicPlanRequest,
    DynamicPlanResponse,
    PlannerService,
)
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
    platform_store=integrations_api.platform_store,
    user_store=auth_dependencies.user_store,
)


class AuthorizeApproverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approver_email: str = Field(min_length=3, max_length=254)


@router.post("/preview", response_model=WorkflowRecord)
def create_workflow_preview(
    request: WorkflowPreviewRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowRecord:
    enforce_rate_limit(
        f"workflows-preview:{current_user.user_id}",
        "WORKFLOW_RATE_LIMIT",
        default_limit=60,
    )
    try:
        intent_request = IntentParseRequest(
            prompt=request.prompt
        )

        return workflow_service.create_preview(
            intent_request,
            owner_id=current_user.user_id,
        )

    except ClarificationRequiredError as exc:
        raise HTTPException(
            status_code=422,
            detail=exc.to_detail(),
        ) from exc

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


@router.post("/plan", response_model=DynamicPlanResponse)
def plan_dynamic_workflow(
    request: DynamicPlanRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> DynamicPlanResponse:
    enforce_rate_limit(
        f"workflows-plan:{current_user.user_id}",
        "WORKFLOW_RATE_LIMIT",
        default_limit=60,
    )
    planner = PlannerService(discovery_service=integrations_api.discovery_service)
    try:
        return planner.build_plan(
            owner_id=current_user.user_id,
            request=request,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (PlanValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/from-plan", response_model=WorkflowRecord)
def create_workflow_from_plan(
    request: DynamicPlanRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowRecord:
    enforce_rate_limit(
        f"workflows-from-plan:{current_user.user_id}",
        "WORKFLOW_RATE_LIMIT",
        default_limit=60,
    )
    planner = PlannerService(discovery_service=integrations_api.discovery_service)
    try:
        plan_response = planner.build_plan(
            owner_id=current_user.user_id,
            request=request,
        )
        return workflow_service.create_from_dynamic_plan(
            owner_id=current_user.user_id,
            prompt=request.prompt,
            merchant_account_id=request.merchant_account_id,
            plan_response=plan_response,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (PlanValidationError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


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
    "/{workflow_id}/authorize-approver",
    response_model=WorkflowRecord,
)
def authorize_workflow_approver(
    workflow_id: str,
    request: AuthorizeApproverRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowRecord:
    target_store = workflow_service.user_store or auth_dependencies.user_store
    user_row = target_store.get_by_email(request.approver_email.strip().lower())
    if user_row is None:
        raise HTTPException(status_code=404, detail="Approver user not found.")
    try:
        return workflow_service.authorize_approver(
            workflow_id=workflow_id,
            owner_id=current_user.user_id,
            approver_id=user_row["user_id"],
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Workflow not found.") from None


@router.post(
    "/{workflow_id}/approve",
    response_model=WorkflowRecord,
)
def approve_workflow(
    workflow_id: str,
    request: WorkflowDecisionRequest | None = Body(default=None),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowRecord:
    try:
        return workflow_service.approve_workflow(
            workflow_id,
            current_user.user_id,
            expected_payload_hash=request.expected_payload_hash if request else None,
            step_up_password=request.step_up_password if request else None,
            reason=request.reason if request else None,
        )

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