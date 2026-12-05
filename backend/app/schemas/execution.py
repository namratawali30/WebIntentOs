from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ExecutionStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    PARTIALLY_SUCCEEDED = "partially_succeeded"
    FAILED = "failed"
    REQUIRES_RECONCILIATION = "requires_reconciliation"
    CANCELLED = "cancelled"
    EXPIRED = "expired"


class ExecutionLog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: datetime
    level: str
    action: str
    message: str


class VerificationCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    passed: bool
    detail: str


class VerificationResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    passed: bool
    checks: list[VerificationCheck] = Field(default_factory=list)
    discrepancies: list[str] = Field(default_factory=list)


class ActionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str
    duration_ms: int
    records_count: int
    selectors_used: list[str] = Field(default_factory=list)
    summary: str


class ExecutionEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_url: str
    applied_filters: dict[str, Any] = Field(default_factory=dict)
    total_duration_ms: int = 0
    source_records_count: int = 0
    step_evidence: list[ActionEvidence] = Field(default_factory=list)
    source_records: list[dict[str, Any]] = Field(default_factory=list)
    verification: VerificationResult | None = None


class ExecutionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_id: str
    workflow_id: str
    owner_id: str | None = None
    merchant_account_id: str | None = None
    status: ExecutionStatus

    started_at: datetime
    finished_at: datetime | None = None

    results: list[dict[str, Any]] = Field(default_factory=list)
    logs: list[ExecutionLog] = Field(default_factory=list)

    error_message: str | None = None
    exception_type: str | None = None
    failed_step: str | None = None
    evidence: ExecutionEvidence | None = None
