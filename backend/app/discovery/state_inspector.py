from datetime import datetime, timezone
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field

from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.integrations.payments.razorpay_schemas import RazorpayPayment, RazorpayRefund
from app.schemas.governance import IntegrationProvider
from app.security.credential_vault import CredentialVaultService
from app.storage.platform_store import PlatformStore


class PaymentEligibilityReport(BaseModel):
    """Live pre-write state check for a target Razorpay payment before planning/execution."""

    model_config = ConfigDict(extra="forbid")

    payment_id: str
    status: str
    captured: bool
    amount_minor: int
    amount_refunded_minor: int
    refundable_amount_minor: int
    currency: str
    eligible_for_refund: bool
    eligible_for_capture: bool
    disqualification_reason: str | None = None
    existing_refunds: list[RazorpayRefund] = Field(default_factory=list)
    inspected_at: datetime


class LiveStateInspector:
    """Inspects real application/merchant state prior to workflow planning or mutation."""

    def __init__(
        self,
        *,
        store: PlatformStore,
        vault_service: CredentialVaultService,
        connector_factory: Callable[..., RazorpayConnector] | None = None,
    ) -> None:
        self.store = store
        self.vault_service = vault_service
        self._connector_factory = connector_factory or (lambda **kw: RazorpayConnector(**kw))

    def _get_connector(self, *, owner_id: str, merchant_account_id: str) -> RazorpayConnector:
        merchant, _, creds = self.vault_service.resolve_active_credentials(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            provider=IntegrationProvider.RAZORPAY,
        )
        return self._connector_factory(
            key_id=str(creds["key_id"]),
            key_secret=str(creds["key_secret"]),
            environment_mode=merchant.environment_mode,
        )

    def inspect_payment_eligibility(
        self,
        *,
        owner_id: str,
        merchant_account_id: str,
        payment_id: str,
        requested_refund_minor: int | None = None,
    ) -> PaymentEligibilityReport:
        connector = self._get_connector(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
        )
        payment: RazorpayPayment = connector.get_payment(payment_id)
        existing_refunds = connector.list_payment_refunds(payment_id, count=50)

        refundable = payment.refundable_amount_minor
        eligible_capture = payment.status == "authorized" and not payment.captured

        eligible_refund = False
        reason: str | None = None
        if not payment.captured and payment.status != "captured":
            reason = f"Payment status is '{payment.status}' (only captured payments can be refunded)."
        elif refundable <= 0:
            reason = "Payment has zero remaining refundable balance."
        elif requested_refund_minor is not None and requested_refund_minor > refundable:
            reason = (
                f"Requested refund {requested_refund_minor} {payment.currency} exceeds "
                f"remaining refundable balance of {refundable} {payment.currency}."
            )
        elif requested_refund_minor is not None and requested_refund_minor <= 0:
            reason = "Requested refund amount must be positive."
        else:
            eligible_refund = True

        return PaymentEligibilityReport(
            payment_id=payment.id,
            status=payment.status,
            captured=payment.captured,
            amount_minor=payment.amount,
            amount_refunded_minor=payment.amount_refunded,
            refundable_amount_minor=refundable,
            currency=payment.currency,
            eligible_for_refund=eligible_refund,
            eligible_for_capture=eligible_capture,
            disqualification_reason=reason,
            existing_refunds=existing_refunds,
            inspected_at=datetime.now(timezone.utc),
        )

    def fetch_recent_payments(
        self,
        *,
        owner_id: str,
        merchant_account_id: str,
        count: int = 20,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[RazorpayPayment]:
        connector = self._get_connector(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
        )
        return connector.list_payments(
            count=count,
            from_ts=from_ts,
            to_ts=to_ts,
        )
