from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status

from app.api import workflows as workflows_api
from app.core.auth_dependencies import get_current_user
from app.core.parameter_validator import ParameterValidationError
from app.core.rate_limiter import enforce_rate_limit
from app.schemas.template import (
    TemplateCreateRequest,
    TemplateInstantiateRequest,
    WorkflowTemplateRecord,
)
from app.schemas.user import AuthenticatedUser
from app.schemas.workflow import WorkflowRecord
from app.storage.template_store import TemplateStore

router = APIRouter(
    prefix="/api/templates",
    tags=["Workflow Templates"],
)

template_store = TemplateStore()


@router.post(
    "",
    response_model=WorkflowTemplateRecord,
    status_code=status.HTTP_201_CREATED,
)
def create_template(
    request: TemplateCreateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowTemplateRecord:
    enforce_rate_limit(
        f"templates:{current_user.user_id}",
        "TEMPLATE_RATE_LIMIT",
        default_limit=30,
    )
    try:
        workflow = workflows_api.workflow_service.get_workflow(
            request.workflow_id,
            current_user.user_id,
        )
    except LookupError:
        raise HTTPException(
            status_code=404,
            detail="Workflow not found.",
        ) from None

    risk_level = workflows_api.workflow_service.permission_manager.assess_risk(workflow)
    template = WorkflowTemplateRecord(
        template_id=str(uuid4()),
        owner_id=current_user.user_id,
        name=request.name.strip(),
        description=(request.description or workflow.description).strip(),
        intent=workflow.intent,
        default_parameters=workflow.parameters,
        steps=workflow.steps,
        risk_level=risk_level,
        requires_approval=True,
        version="1.0.0",
        created_at=datetime.now(timezone.utc),
    )
    template_store.save(template)
    return template


@router.get("", response_model=list[WorkflowTemplateRecord])
def list_templates(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[WorkflowTemplateRecord]:
    return template_store.list_by_owner(current_user.user_id)


@router.post(
    "/{template_id}/instantiate",
    response_model=WorkflowRecord,
)
def instantiate_template(
    template_id: str,
    request: TemplateInstantiateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> WorkflowRecord:
    template = template_store.get_owned(template_id, current_user.user_id)
    if template is None:
        raise HTTPException(
            status_code=404,
            detail="Workflow template not found.",
        )

    merged_updates = {}
    if request.date_from is not None and request.date_to is not None:
        merged_updates["date_from"] = request.date_from
        merged_updates["date_to"] = request.date_to
        merged_updates["month"] = None
        merged_updates["year"] = None
    if request.status is not None:
        merged_updates["status"] = request.status
    if request.order_status is not None:
        merged_updates["order_status"] = request.order_status

    parameters = template.default_parameters.model_copy(update=merged_updates)

    if parameters.date_from is None or parameters.date_to is None:
        raise HTTPException(
            status_code=422,
            detail="Both date_from and date_to are required to instantiate a workflow.",
        )

    try:
        return workflows_api.workflow_service.create_structured_workflow(
            owner_id=current_user.user_id,
            intent=template.intent,
            description=f"[{template.name}] {template.description}",
            parameters=parameters,
            steps=template.steps,
            confidence=1.0,
        )
    except ParameterValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
