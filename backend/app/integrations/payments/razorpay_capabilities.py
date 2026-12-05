from datetime import datetime, timezone
from typing import Callable

from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.integrations.payments.razorpay_errors import (
    RazorpayAuthError,
    RazorpayError,
    RazorpayFeatureDisabledError,
)
from app.integrations.payments.razorpay_schemas import (
    CapabilityProbeResult,
    MerchantCapabilityMatrix,
)
from app.schemas.governance import IntegrationProvider, IntegrationStatus
from app.security.credential_vault import CredentialVaultService
from app.security.redaction import redact_text
from app.storage.platform_store import PlatformStore


RAZORPAY_PAYMENTS_READ = "razorpay:payments:read"
RAZORPAY_REFUNDS_READ = "razorpay:refunds:read"
RAZORPAY_ORDERS_READ = "razorpay:orders:read"
RAZORPAY_SETTLEMENTS_READ = "razorpay:settlements:read"
RAZORPAY_DISPUTES_READ = "razorpay:disputes:read"
RAZORPAY_REFUNDS_CREATE = "razorpay:refunds:create"
RAZORPAY_PAYMENTS_CAPTURE = "razorpay:payments:capture"


class RazorpayCapabilityProbe:
    """
    Discovers which Razorpay capabilities are actually enabled on a merchant's
    account via non-destructive minimal read probes, persisting the capability matrix.
    """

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

    def probe_merchant(
        self,
        *,
        owner_id: str,
        merchant_account_id: str,
    ) -> MerchantCapabilityMatrix:
        merchant, record, creds = self.vault_service.resolve_active_credentials(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            provider=IntegrationProvider.RAZORPAY,
        )
        connector = self._connector_factory(
            key_id=str(creds["key_id"]),
            key_secret=str(creds["key_secret"]),
            environment_mode=merchant.environment_mode,
        )

        read_probes: list[tuple[str, Callable[[], object]]] = [
            (RAZORPAY_PAYMENTS_READ, lambda: connector.list_payments(count=1)),
            (RAZORPAY_REFUNDS_READ, lambda: connector.list_refunds(count=1)),
            (RAZORPAY_ORDERS_READ, lambda: connector.list_orders(count=1)),
            (RAZORPAY_SETTLEMENTS_READ, lambda: connector.list_settlements(count=1)),
            (RAZORPAY_DISPUTES_READ, lambda: connector.list_disputes(count=1)),
        ]

        results: list[CapabilityProbeResult] = []
        enabled_ids: list[str] = []

        for capability_id, probe_fn in read_probes:
            try:
                probe_fn()
                results.append(
                    CapabilityProbeResult(
                        capability_id=capability_id,
                        supported=True,
                        status="enabled",
                        reason="Verified via read-only API probe.",
                    )
                )
                enabled_ids.append(capability_id)
            except RazorpayAuthError as exc:
                now = datetime.now(timezone.utc)
                updated = record.model_copy(
                    update={
                        "status": IntegrationStatus.ERROR,
                        "last_error_code": exc.code,
                        "updated_at": now,
                    }
                )
                self.store.save_integration(updated)
                self.store.append_audit_event(
                    owner_id=owner_id,
                    merchant_account_id=merchant_account_id,
                    actor_id=owner_id,
                    event_type="integration.probe_auth_failed",
                    resource_type="integration",
                    resource_id=record.integration_id,
                    payload={"error_code": exc.code},
                )
                raise
            except RazorpayFeatureDisabledError as exc:
                results.append(
                    CapabilityProbeResult(
                        capability_id=capability_id,
                        supported=False,
                        status="disabled_by_account",
                        reason=redact_text(str(exc)),
                    )
                )
            except RazorpayError as exc:
                results.append(
                    CapabilityProbeResult(
                        capability_id=capability_id,
                        supported=False,
                        status="probe_unavailable",
                        reason=redact_text(str(exc)),
                    )
                )

        # Write capabilities require underlying payment & refund inspection support
        if RAZORPAY_PAYMENTS_READ in enabled_ids and RAZORPAY_REFUNDS_READ in enabled_ids:
            results.append(
                CapabilityProbeResult(
                    capability_id=RAZORPAY_REFUNDS_CREATE,
                    supported=True,
                    status="approval_gated",
                    reason="Refund initiation eligible with pre-check, policy approval, and payload hash lock.",
                )
            )
            enabled_ids.append(RAZORPAY_REFUNDS_CREATE)

        if RAZORPAY_PAYMENTS_READ in enabled_ids:
            results.append(
                CapabilityProbeResult(
                    capability_id=RAZORPAY_PAYMENTS_CAPTURE,
                    supported=True,
                    status="approval_gated",
                    reason="Payment capture eligible with pre-check, policy approval, and payload hash lock.",
                )
            )
            enabled_ids.append(RAZORPAY_PAYMENTS_CAPTURE)

        now = datetime.now(timezone.utc)
        updated_record = record.model_copy(
            update={
                "status": IntegrationStatus.ACTIVE,
                "capabilities": list(enabled_ids),
                "last_verified_at": now,
                "last_error_code": None,
                "updated_at": now,
            }
        )
        self.store.save_integration(updated_record)
        self.store.append_audit_event(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            actor_id=owner_id,
            event_type="integration.capabilities_discovered",
            resource_type="integration",
            resource_id=record.integration_id,
            payload={"enabled_capabilities": enabled_ids},
        )

        return MerchantCapabilityMatrix(
            merchant_account_id=merchant_account_id,
            provider=IntegrationProvider.RAZORPAY.value,
            environment_mode=merchant.environment_mode.value,
            verified_at=now,
            capabilities=results,
            enabled_capability_ids=enabled_ids,
        )
