from fastapi import APIRouter, Depends

from app.api import (
    executions as executions_api,
    templates as templates_api,
    workflows as workflows_api,
)
from app.core.analytics_service import AnalyticsService
from app.core.auth_dependencies import get_current_user
from app.schemas.analytics import AnalyticsSummaryResponse
from app.schemas.user import AuthenticatedUser

router = APIRouter(
    prefix="/api/analytics",
    tags=["Operational Analytics"],
)


@router.get("/summary", response_model=AnalyticsSummaryResponse)
def get_analytics_summary(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> AnalyticsSummaryResponse:
    service = AnalyticsService(
        workflow_store=workflows_api.store,
        execution_store=executions_api.execution_store,
        template_store=templates_api.template_store,
    )
    return service.summarize_for_owner(current_user.user_id)
