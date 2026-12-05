from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.schemas.governance import AuditEventRecord
from app.security.redaction import redact_value
from app.storage.platform_store import PlatformStore


class AuditVerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chain_valid: bool
    events_verified: int
    verified_at: datetime


class AuditService:
    """Appends secret-scrubbed audit events and verifies SHA-256 chain integrity."""

    def __init__(self, store: PlatformStore) -> None:
        self.store = store

    def record(
        self,
        *,
        owner_id: str,
        actor_id: str,
        event_type: str,
        resource_type: str,
        resource_id: str,
        payload: dict[str, Any] | None = None,
        merchant_account_id: str | None = None,
    ) -> AuditEventRecord:
        safe_payload = redact_value(payload or {})
        if not isinstance(safe_payload, dict):
            safe_payload = {}
        return self.store.append_audit_event(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            actor_id=actor_id,
            event_type=event_type,
            resource_type=resource_type,
            resource_id=resource_id,
            payload=safe_payload,
        )

    def list_events(self, owner_id: str, limit: int = 100) -> list[AuditEventRecord]:
        return self.store.list_audit_events_by_owner(owner_id, limit=limit)

    def verify_integrity(self) -> AuditVerificationResult:
        valid, count = self.store.verify_audit_chain()
        return AuditVerificationResult(
            chain_valid=valid,
            events_verified=count,
            verified_at=datetime.now(timezone.utc),
        )
