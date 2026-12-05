from typing import Callable

from pydantic import BaseModel, ConfigDict

from app.discovery.capability_discovery import CapabilityDiscoveryService, CapabilitySnapshot
from app.discovery.state_inspector import LiveStateInspector, PaymentEligibilityReport
from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.integrations.payments.razorpay_schemas import MerchantCapabilityMatrix, RazorpayPayment
from app.security.credential_vault import CredentialVaultService
from app.storage.platform_store import PlatformStore


class ApplicationDiscoverySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_snapshot: CapabilitySnapshot
    payment_eligibility: PaymentEligibilityReport | None = None


class ApplicationDiscoveryService:
    """High-level facade coordinating capability discovery and target resource inspection."""

    def __init__(
        self,
        *,
        store: PlatformStore,
        vault_service: CredentialVaultService,
        connector_factory: Callable[..., RazorpayConnector] | None = None,
    ) -> None:
        self.capabilities = CapabilityDiscoveryService(
            store=store,
            vault_service=vault_service,
            connector_factory=connector_factory,
        )
        self.state_inspector = LiveStateInspector(
            store=store,
            vault_service=vault_service,
            connector_factory=connector_factory,
        )

    def probe_razorpay(
        self,
        *,
        owner_id: str,
        merchant_account_id: str,
    ) -> MerchantCapabilityMatrix:
        return self.capabilities.razorpay_probe.probe_merchant(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
        )

    def discover_context(
        self,
        *,
        owner_id: str,
        merchant_account_id: str | None = None,
        payment_id: str | None = None,
        requested_refund_minor: int | None = None,
        refresh_live: bool = False,
    ) -> ApplicationDiscoverySummary:
        snapshot = self.capabilities.discover_for_merchant(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            refresh_live=refresh_live,
        )
        eligibility = None
        if merchant_account_id and payment_id:
            eligibility = self.state_inspector.inspect_payment_eligibility(
                owner_id=owner_id,
                merchant_account_id=merchant_account_id,
                payment_id=payment_id,
                requested_refund_minor=requested_refund_minor,
            )
        return ApplicationDiscoverySummary(
            capability_snapshot=snapshot,
            payment_eligibility=eligibility,
        )

    def list_razorpay_payments(
        self,
        *,
        owner_id: str,
        merchant_account_id: str,
        count: int = 20,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[RazorpayPayment]:
        return self.state_inspector.fetch_recent_payments(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            count=count,
            from_ts=from_ts,
            to_ts=to_ts,
        )
