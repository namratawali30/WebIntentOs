import logging
from typing import NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field

from app.core.auth_dependencies import get_current_user
from app.core.rate_limiter import enforce_rate_limit
from app.discovery.application_discovery import ApplicationDiscoveryService
from app.discovery.capability_discovery import CapabilitySnapshot
from app.discovery.state_inspector import PaymentEligibilityReport
from app.integrations.payments.razorpay_errors import (
    RazorpayAuthError,
    RazorpayError,
    RazorpayFeatureDisabledError,
    RazorpayNotFoundError,
    RazorpayRateLimitError,
    RazorpayValidationError,
)
from app.integrations.payments.razorpay_schemas import (
    MerchantCapabilityMatrix,
    RazorpayPayment,
)
from app.schemas.governance import (
    EnvironmentMode,
    IntegrationProvider,
    IntegrationPublicView,
    MerchantAccountRecord,
)
from app.schemas.user import AuthenticatedUser
from app.security.credential_vault import CredentialVaultError, CredentialVaultService
from app.security.redaction import redact_text
from app.storage.platform_store import PlatformStore


router = APIRouter(
    prefix="/api/merchants",
    tags=["Merchants & Integrations"],
)

logger = logging.getLogger(__name__)

platform_store = PlatformStore()
vault_service = CredentialVaultService(store=platform_store)
discovery_service = ApplicationDiscoveryService(
    store=platform_store,
    vault_service=vault_service,
)


class MerchantCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str = Field(min_length=2, max_length=120)
    environment_mode: EnvironmentMode = EnvironmentMode.LIVE
    default_currency: str = Field(default="INR", min_length=3, max_length=3)


class RazorpayCredentialsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key_id: str = Field(min_length=10, max_length=80, repr=False)
    key_secret: str = Field(min_length=16, max_length=128, repr=False)
    webhook_secret: str | None = Field(default=None, min_length=12, max_length=256, repr=False)


def _handle_vault_error(exc: Exception) -> NoReturn:
    if isinstance(exc, RazorpayAuthError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Upstream Razorpay authentication rejected stored credentials: {redact_text(str(exc))}",
        ) from exc
    if isinstance(exc, RazorpayFeatureDisabledError):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=redact_text(str(exc)),
        ) from exc
    if isinstance(exc, RazorpayNotFoundError):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=redact_text(str(exc)),
        ) from exc
    if isinstance(exc, RazorpayValidationError):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=redact_text(str(exc)),
        ) from exc
    if isinstance(exc, RazorpayRateLimitError):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=redact_text(str(exc)),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from exc
    if isinstance(exc, RazorpayError):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=redact_text(str(exc)),
        ) from exc
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, (CredentialVaultError, ValueError)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=redact_text(str(exc)),
        ) from exc
    logger.error("Unexpected vault operation failure: %s", redact_text(str(exc)))
    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Failed to process merchant integration request.",
    ) from exc


@router.post("", response_model=MerchantAccountRecord, status_code=status.HTTP_201_CREATED)
def create_merchant_account(
    request: MerchantCreateRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> MerchantAccountRecord:
    enforce_rate_limit(
        f"merchants-create:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=30,
    )
    try:
        return vault_service.create_merchant_account(
            owner_id=current_user.user_id,
            display_name=request.display_name,
            environment_mode=request.environment_mode,
            default_currency=request.default_currency,
        )
    except Exception as exc:
        _handle_vault_error(exc)


@router.get("", response_model=list[MerchantAccountRecord])
def list_merchant_accounts(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[MerchantAccountRecord]:
    enforce_rate_limit(
        f"merchants-list:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=60,
    )
    return platform_store.list_merchant_accounts_by_owner(current_user.user_id)


@router.post(
    "/{merchant_account_id}/integrations/razorpay",
    response_model=IntegrationPublicView,
)
def configure_razorpay_integration(
    merchant_account_id: str,
    request: RazorpayCredentialsRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> IntegrationPublicView:
    enforce_rate_limit(
        f"integrations-config:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=30,
    )
    try:
        return vault_service.configure_razorpay_credentials(
            owner_id=current_user.user_id,
            merchant_account_id=merchant_account_id,
            key_id=request.key_id,
            key_secret=request.key_secret,
            webhook_secret=request.webhook_secret,
        )
    except Exception as exc:
        _handle_vault_error(exc)


@router.get(
    "/{merchant_account_id}/integrations",
    response_model=list[IntegrationPublicView],
)
def list_merchant_integrations(
    merchant_account_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[IntegrationPublicView]:
    enforce_rate_limit(
        f"integrations-list:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=60,
    )
    merchant = platform_store.get_merchant_account_owned(merchant_account_id, current_user.user_id)
    if merchant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Merchant account not found for owner.",
        )
    return platform_store.list_integrations_public(
        owner_id=current_user.user_id,
        merchant_account_id=merchant_account_id,
    )


@router.post(
    "/{merchant_account_id}/integrations/{provider}/revoke",
    response_model=IntegrationPublicView,
)
def revoke_merchant_integration(
    merchant_account_id: str,
    provider: IntegrationProvider,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> IntegrationPublicView:
    enforce_rate_limit(
        f"integrations-revoke:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=30,
    )
    try:
        return vault_service.revoke_integration(
            owner_id=current_user.user_id,
            merchant_account_id=merchant_account_id,
            provider=provider,
        )
    except Exception as exc:
        _handle_vault_error(exc)


@router.post(
    "/{merchant_account_id}/integrations/razorpay/probe",
    response_model=MerchantCapabilityMatrix,
)
def probe_razorpay_capabilities(
    merchant_account_id: str,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> MerchantCapabilityMatrix:
    enforce_rate_limit(
        f"integrations-probe:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=20,
    )
    try:
        return discovery_service.probe_razorpay(
            owner_id=current_user.user_id,
            merchant_account_id=merchant_account_id,
        )
    except Exception as exc:
        _handle_vault_error(exc)


@router.get(
    "/{merchant_account_id}/capabilities",
    response_model=CapabilitySnapshot,
)
def get_merchant_capabilities(
    merchant_account_id: str,
    refresh_live: bool = Query(default=False),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> CapabilitySnapshot:
    enforce_rate_limit(
        f"integrations-caps:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=60,
    )
    merchant = platform_store.get_merchant_account_owned(merchant_account_id, current_user.user_id)
    if merchant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Merchant account not found for owner.",
        )
    try:
        return discovery_service.capabilities.discover_for_merchant(
            owner_id=current_user.user_id,
            merchant_account_id=merchant_account_id,
            refresh_live=refresh_live,
        )
    except Exception as exc:
        _handle_vault_error(exc)


@router.get(
    "/{merchant_account_id}/razorpay/payments",
    response_model=list[RazorpayPayment],
)
def list_live_razorpay_payments(
    merchant_account_id: str,
    count: int = Query(default=20, ge=1, le=100),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> list[RazorpayPayment]:
    enforce_rate_limit(
        f"razorpay-read:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=60,
    )
    try:
        return discovery_service.list_razorpay_payments(
            owner_id=current_user.user_id,
            merchant_account_id=merchant_account_id,
            count=count,
        )
    except Exception as exc:
        _handle_vault_error(exc)


@router.get(
    "/{merchant_account_id}/razorpay/payments/{payment_id}/eligibility",
    response_model=PaymentEligibilityReport,
)
def inspect_razorpay_payment_eligibility(
    merchant_account_id: str,
    payment_id: str,
    requested_refund_minor: int | None = Query(default=None, ge=1),
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> PaymentEligibilityReport:
    enforce_rate_limit(
        f"razorpay-read:{current_user.user_id}",
        "INTEGRATION_RATE_LIMIT",
        default_limit=60,
    )
    try:
        return discovery_service.state_inspector.inspect_payment_eligibility(
            owner_id=current_user.user_id,
            merchant_account_id=merchant_account_id,
            payment_id=payment_id,
            requested_refund_minor=requested_refund_minor,
        )
    except Exception as exc:
        _handle_vault_error(exc)
