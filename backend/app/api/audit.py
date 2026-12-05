from fastapi import APIRouter, Depends, Query

from app.api import integrations as integrations_api
from app.audit.audit_logger import AuditService, AuditVerificationResult
from app.core.auth_dependencies import get_current_user
from app.core.rate_limiter import enforce_rate_limit
from app.schemas.governance import AuditEventRecord
from app.schemas.user import AuthenticatedUser
from app.security.production_readiness import (
    ProductionReadinessReport,
    evaluate_production_readiness,
)


router = APIRouter(
    prefix="/api/audit",
    tags=["Audit & Compliance"],
)


def _audit_service() -> AuditService:
    return AuditService(store=integrations_api.platform_store)


@router.get("/events", response_model=list[AuditEventRecord])
def list_audit_events(
    limit: int = Query(default=100, ge=1, le=250),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[AuditEventRecord]:
    enforce_rate_limit(
        f"audit-events:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=60,
    )
    return _audit_service().list_events(current_user.user_id, limit=limit)


@router.get("/verify", response_model=AuditVerificationResult)
def verify_audit_chain(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> AuditVerificationResult:
    enforce_rate_limit(
        f"audit-verify:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=30,
    )
    return _audit_service().verify_integrity()


@router.get("/readiness", response_model=ProductionReadinessReport)
def get_production_readiness(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> ProductionReadinessReport:
    enforce_rate_limit(
        f"audit-readiness:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=30,
    )
    return evaluate_production_readiness(integrations_api.platform_store)
