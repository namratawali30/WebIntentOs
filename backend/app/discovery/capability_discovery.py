from datetime import datetime, timezone
from typing import Callable

from pydantic import BaseModel, ConfigDict, Field

from app.integrations.payments.razorpay_capabilities import RazorpayCapabilityProbe
from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.schemas.governance import IntegrationProvider
from app.security.credential_vault import CredentialVaultService
from app.storage.platform_store import PlatformStore


class DiscoveredCapability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_id: str
    provider: str
    status: str
    requires_approval: bool


class CapabilitySnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    owner_id: str
    merchant_account_id: str | None = None
    captured_at: datetime
    capabilities: list[DiscoveredCapability] = Field(default_factory=list)


_MOCK_OPS_CAPABILITIES: list[DiscoveredCapability] = [
    DiscoveredCapability(
        capability_id="mock_ops:transactions:read",
        provider=IntegrationProvider.MOCK_OPERATIONS.value,
        status="enabled",
        requires_approval=False,
    ),
    DiscoveredCapability(
        capability_id="mock_ops:orders:read",
        provider=IntegrationProvider.MOCK_OPERATIONS.value,
        status="enabled",
        requires_approval=False,
    ),
    DiscoveredCapability(
        capability_id="mock_ops:reports:generate",
        provider=IntegrationProvider.MOCK_OPERATIONS.value,
        status="enabled",
        requires_approval=False,
    ),
    DiscoveredCapability(
        capability_id="mock_ops:transactions:flag_review",
        provider=IntegrationProvider.MOCK_OPERATIONS.value,
        status="approval_gated",
        requires_approval=True,
    ),
]

_RAZORPAY_WRITE_CAPABILITIES = {
    "razorpay:refunds:create",
    "razorpay:payments:capture",
}


class CapabilityDiscoveryService:
    """Unified capability inventory across internal mock_operations and live Razorpay merchants."""

    def __init__(
        self,
        *,
        store: PlatformStore,
        vault_service: CredentialVaultService,
        connector_factory: Callable[..., RazorpayConnector] | None = None,
    ) -> None:
        self.store = store
        self.vault_service = vault_service
        self.razorpay_probe = RazorpayCapabilityProbe(
            store=store,
            vault_service=vault_service,
            connector_factory=connector_factory,
        )

    def discover_for_merchant(
        self,
        *,
        owner_id: str,
        merchant_account_id: str | None = None,
        refresh_live: bool = False,
    ) -> CapabilitySnapshot:
        capabilities = list(_MOCK_OPS_CAPABILITIES)

        if merchant_account_id:
            if refresh_live:
                matrix = self.razorpay_probe.probe_merchant(
                    owner_id=owner_id,
                    merchant_account_id=merchant_account_id,
                )
                rzp_caps = matrix.enabled_capability_ids
            else:
                public_ints = self.store.list_integrations_public(owner_id, merchant_account_id)
                rzp_caps = []
                for item in public_ints:
                    if item.provider == IntegrationProvider.RAZORPAY and item.status.value == "active":
                        rzp_caps = list(item.capabilities)
                        break

            for cap_id in rzp_caps:
                is_write = cap_id in _RAZORPAY_WRITE_CAPABILITIES
                capabilities.append(
                    DiscoveredCapability(
                        capability_id=cap_id,
                        provider=IntegrationProvider.RAZORPAY.value,
                        status="approval_gated" if is_write else "enabled",
                        requires_approval=is_write,
                    )
                )

        return CapabilitySnapshot(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            captured_at=datetime.now(timezone.utc),
            capabilities=capabilities,
        )
