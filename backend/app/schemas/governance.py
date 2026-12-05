from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.sanitization import sanitize_plain_text


class EnvironmentMode(str, Enum):
    LIVE = "live"
    TEST = "test"


class IntegrationProvider(str, Enum):
    RAZORPAY = "razorpay"
    MOCK_OPERATIONS = "mock_operations"


class IntegrationStatus(str, Enum):
    ACTIVE = "active"
    DISABLED = "disabled"
    REVOKED = "revoked"
    ERROR = "error"


class MerchantAccountStatus(str, Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    ARCHIVED = "archived"


class ApprovalDecisionStatus(str, Enum):
    APPROVED = "approved"
    REJECTED = "rejected"
    CONSUMED = "consumed"
    REVOKED = "revoked"
    EXPIRED = "expired"


class IdempotencyStatus(str, Enum):
    IN_PROGRESS = "in_progress"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    REQUIRES_RECONCILIATION = "requires_reconciliation"


class ReconciliationStatus(str, Enum):
    PENDING = "pending"
    MATCHED_SUCCEEDED = "matched_succeeded"
    MATCHED_FAILED = "matched_failed"
    RESOLVED_MANUAL = "resolved_manual"
    ESCALATED = "escalated"


class WebhookProcessingStatus(str, Enum):
    RECEIVED = "received"
    PROCESSED = "processed"
    DUPLICATE = "duplicate"
    REJECTED = "rejected"
    FAILED = "failed"


class MerchantAccountRecord(BaseModel):
    """Represents an isolated merchant/tenant workspace owned by an operator or org."""

    model_config = ConfigDict(extra="forbid")

    merchant_account_id: str = Field(min_length=3, max_length=128)
    owner_id: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=2, max_length=120)
    environment_mode: EnvironmentMode = EnvironmentMode.LIVE
    status: MerchantAccountStatus = MerchantAccountStatus.ACTIVE
    default_currency: str = Field(default="INR", min_length=3, max_length=3)
    created_at: datetime
    updated_at: datetime

    @field_validator("display_name")
    @classmethod
    def sanitize_display_name(cls, value: str) -> str:
        cleaned = sanitize_plain_text(value, allow_newlines=False)
        if len(cleaned) < 2:
            raise ValueError("Merchant display name must contain at least 2 characters.")
        return cleaned

    @field_validator("default_currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 3 or not normalized.isalpha():
            raise ValueError("Currency must be a 3-letter ISO code.")
        return normalized


class IntegrationRecord(BaseModel):
    """Internal credential-bearing integration row; never serialize directly to HTTP responses."""

    model_config = ConfigDict(extra="forbid")

    integration_id: str = Field(min_length=3, max_length=128)
    merchant_account_id: str = Field(min_length=3, max_length=128)
    owner_id: str = Field(min_length=1, max_length=128)
    provider: IntegrationProvider
    environment_mode: EnvironmentMode
    status: IntegrationStatus = IntegrationStatus.ACTIVE
    key_id_masked: str = Field(min_length=4, max_length=64)
    credential_fingerprint: str = Field(min_length=16, max_length=128)
    encrypted_credentials: str = Field(min_length=16)
    capabilities: list[str] = Field(default_factory=list)
    last_verified_at: datetime | None = None
    last_error_code: str | None = None
    created_at: datetime
    updated_at: datetime


class IntegrationPublicView(BaseModel):
    """Safe API projection of an integration omitting sealed credential ciphertext."""

    model_config = ConfigDict(extra="forbid")

    integration_id: str
    merchant_account_id: str
    owner_id: str
    provider: IntegrationProvider
    environment_mode: EnvironmentMode
    status: IntegrationStatus
    key_id_masked: str
    credential_fingerprint: str
    capabilities: list[str] = Field(default_factory=list)
    last_verified_at: datetime | None = None
    last_error_code: str | None = None
    created_at: datetime
    updated_at: datetime


class ApprovalRecord(BaseModel):
    """Cryptographically payload-bound human approval record for high-impact execution."""

    model_config = ConfigDict(extra="forbid")

    approval_id: str = Field(min_length=3, max_length=128)
    workflow_id: str = Field(min_length=3, max_length=128)
    owner_id: str = Field(min_length=1, max_length=128)
    merchant_account_id: str | None = None
    approver_id: str = Field(min_length=1, max_length=128)
    decision: ApprovalDecisionStatus
    payload_hash: str = Field(min_length=64, max_length=64)
    policy_version: str = Field(min_length=1, max_length=32)
    risk_level: str = Field(min_length=1, max_length=32)
    action_id: str | None = None
    resource_id: str | None = None
    amount_minor: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    reason: str | None = Field(default=None, max_length=500)
    expires_at: datetime
    created_at: datetime
    consumed_at: datetime | None = None
    execution_id: str | None = None

    @field_validator("payload_hash")
    @classmethod
    def validate_sha256_hex(cls, value: str) -> str:
        lowered = value.strip().lower()
        if len(lowered) != 64 or any(c not in "0123456789abcdef" for c in lowered):
            raise ValueError("payload_hash must be a 64-character lowercase SHA-256 hex digest.")
        return lowered


class IdempotencyRecord(BaseModel):
    """Server-persisted idempotency lock preventing duplicate external mutations."""

    model_config = ConfigDict(extra="forbid")

    idempotency_key: str = Field(min_length=8, max_length=128)
    owner_id: str = Field(min_length=1, max_length=128)
    merchant_account_id: str | None = None
    workflow_id: str = Field(min_length=3, max_length=128)
    execution_id: str = Field(min_length=3, max_length=128)
    action_id: str = Field(min_length=1, max_length=128)
    payload_hash: str = Field(min_length=64, max_length=64)
    status: IdempotencyStatus = IdempotencyStatus.IN_PROGRESS
    provider_reference_id: str | None = None
    response_summary: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


class ReconciliationRecord(BaseModel):
    """Tracks uncertain-outcome mutations that require provider state reconciliation before retry."""

    model_config = ConfigDict(extra="forbid")

    reconciliation_id: str = Field(min_length=3, max_length=128)
    execution_id: str = Field(min_length=3, max_length=128)
    workflow_id: str = Field(min_length=3, max_length=128)
    owner_id: str = Field(min_length=1, max_length=128)
    merchant_account_id: str | None = None
    provider: IntegrationProvider
    action_id: str = Field(min_length=1, max_length=128)
    resource_id: str | None = None
    idempotency_key: str | None = None
    status: ReconciliationStatus = ReconciliationStatus.PENDING
    reason: str = Field(min_length=3, max_length=1000)
    provider_state: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    resolved_at: datetime | None = None
    resolved_by: str | None = None


class WebhookEventRecord(BaseModel):
    """Deduplicated inbound webhook event log."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=3, max_length=128)
    provider: IntegrationProvider
    event_type: str = Field(min_length=1, max_length=128)
    merchant_account_id: str | None = None
    signature_verified: bool
    payload_sha256: str = Field(min_length=64, max_length=64)
    payload_json: str
    status: WebhookProcessingStatus = WebhookProcessingStatus.RECEIVED
    error_message: str | None = None
    received_at: datetime
    processed_at: datetime | None = None


class AuditEventRecord(BaseModel):
    """Append-only tamper-evident audit trail record with SHA-256 hash chaining."""

    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(min_length=3, max_length=128)
    sequence_no: int = Field(ge=1)
    owner_id: str = Field(min_length=1, max_length=128)
    merchant_account_id: str | None = None
    actor_id: str = Field(min_length=1, max_length=128)
    event_type: str = Field(min_length=2, max_length=128)
    resource_type: str = Field(min_length=2, max_length=64)
    resource_id: str = Field(min_length=1, max_length=128)
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str = Field(min_length=64, max_length=64)
    event_hash: str = Field(min_length=64, max_length=64)
    created_at: datetime
