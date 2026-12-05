from datetime import datetime, timedelta, timezone
import os

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import verify_password
from app.registry.workflow_registry import RiskLevel, WorkflowRegistry
from app.schemas.governance import IntegrationProvider, IntegrationStatus, MerchantAccountStatus
from app.schemas.workflow import WorkflowRecord
from app.storage.platform_store import PlatformStore


CRITICAL_FINANCIAL_ACTIONS = {
    "razorpay_create_refund",
    "razorpay_capture_payment",
}


class PolicyViolationError(PermissionError):
    """Raised when a workflow fails financial, authorization, or operational policy checks."""


class PolicyAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    risk_level: str
    is_financial_write: bool
    requires_approval: bool
    requires_step_up: bool
    requires_dual_control: bool
    amount_minor: int | None = None
    currency: str | None = None
    daily_writes_used: int = 0
    max_single_amount_minor: int
    max_daily_writes: int
    reasons: list[str] = Field(default_factory=list)


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class FinancialPolicyEngine:
    """
    Evaluates amount caps, daily write frequency limits, merchant/integration
    readiness, step-up authentication, and dual-control separation of duties.
    """

    def __init__(
        self,
        *,
        registry: WorkflowRegistry,
        store: PlatformStore,
    ) -> None:
        self.registry = registry
        self.store = store

    def evaluate_approval_request(
        self,
        *,
        workflow: WorkflowRecord,
        approver_id: str,
        step_up_password: str | None = None,
        approver_password_hash: str | None = None,
    ) -> PolicyAssessment:
        highest_risk = self.registry.highest_risk_level(workflow.steps)
        action_names = [s.action for s in workflow.steps]
        is_financial_write = any(a in CRITICAL_FINANCIAL_ACTIONS for a in action_names)

        max_single_amount = _env_int("WEBINTENTOS_MAX_REFUND_MINOR", 500_000)
        max_daily_writes = _env_int("WEBINTENTOS_MAX_DAILY_CRITICAL_WRITES", 10)
        dual_control_threshold = _env_int("WEBINTENTOS_DUAL_CONTROL_THRESHOLD_MINOR", 100_000)
        enforce_dual_control = _env_bool("WEBINTENTOS_ENFORCE_DUAL_CONTROL", False)
        require_step_up = _env_bool("WEBINTENTOS_REQUIRE_STEP_UP_FOR_CRITICAL", True)

        amount_minor = workflow.parameters.amount_minor
        currency = workflow.parameters.currency

        if not is_financial_write:
            return PolicyAssessment(
                risk_level=highest_risk,
                is_financial_write=False,
                requires_approval=True,
                requires_step_up=False,
                requires_dual_control=False,
                amount_minor=amount_minor,
                currency=currency,
                max_single_amount_minor=max_single_amount,
                max_daily_writes=max_daily_writes,
            )

        if not workflow.owner_id or not workflow.merchant_account_id:
            raise PolicyViolationError(
                "Critical financial operations must be bound to an owner and merchant account."
            )

        merchant = self.store.get_merchant_account_owned(
            workflow.merchant_account_id,
            workflow.owner_id,
        )
        if merchant is None or merchant.status != MerchantAccountStatus.ACTIVE:
            raise PolicyViolationError("Target merchant account is missing or inactive.")

        integration = self.store.get_integration_internal(
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            provider=IntegrationProvider.RAZORPAY,
            environment_mode=merchant.environment_mode,
        )
        if integration is None or integration.status != IntegrationStatus.ACTIVE:
            raise PolicyViolationError("Active Razorpay integration is required for critical actions.")

        if amount_minor is not None and amount_minor > max_single_amount:
            raise PolicyViolationError(
                f"Requested amount ({amount_minor}) exceeds policy single-transaction cap ({max_single_amount})."
            )

        since_24h = datetime.now(timezone.utc) - timedelta(hours=24)
        daily_writes_used = self.store.count_recent_audit_events(
            owner_id=workflow.owner_id,
            event_type="execution.critical_write_started",
            since=since_24h,
        )
        if daily_writes_used >= max_daily_writes:
            raise PolicyViolationError(
                f"Daily critical write limit reached ({daily_writes_used}/{max_daily_writes} in 24h)."
            )

        needs_dual_control = enforce_dual_control or (
            amount_minor is not None and amount_minor >= dual_control_threshold
        )
        if needs_dual_control and approver_id == workflow.owner_id:
            raise PolicyViolationError(
                "Separation of duties required: workflow creator cannot self-approve this critical operation."
            )

        if approver_id != workflow.owner_id and approver_id not in workflow.authorized_approver_ids:
            raise PolicyViolationError(
                "Approver is not authorized for this workflow."
            )

        if require_step_up:
            if not step_up_password or not approver_password_hash:
                raise PolicyViolationError(
                    "Step-up password verification is required to approve critical financial actions."
                )
            if not verify_password(step_up_password, approver_password_hash):
                raise PolicyViolationError("Step-up password verification failed.")

        reasons = [
            f"Risk level: {RiskLevel.CRITICAL.value}",
            f"Daily critical writes: {daily_writes_used}/{max_daily_writes}",
        ]
        if needs_dual_control:
            reasons.append("Dual-control separation of duties verified.")
        if require_step_up:
            reasons.append("Step-up re-authentication verified.")

        return PolicyAssessment(
            risk_level=highest_risk,
            is_financial_write=True,
            requires_approval=True,
            requires_step_up=require_step_up,
            requires_dual_control=needs_dual_control,
            amount_minor=amount_minor,
            currency=currency,
            daily_writes_used=daily_writes_used,
            max_single_amount_minor=max_single_amount,
            max_daily_writes=max_daily_writes,
            reasons=reasons,
        )
