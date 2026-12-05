from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.sanitization import sanitize_plain_text
from app.schemas.intent import (
    IntentParameters,
    IntentType,
    WorkflowStep,
)


class WorkflowStatus(str, Enum):
    DRAFT = "draft"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"
    REQUIRES_RECONCILIATION = "requires_reconciliation"
    EXPIRED = "expired"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class WorkflowPreviewRequest(BaseModel):
    """Request payload for previewing a workflow."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=5, max_length=2000)

    @field_validator("prompt")
    @classmethod
    def sanitize_prompt(cls, value: str) -> str:
        cleaned = sanitize_plain_text(value, allow_newlines=True)
        if len(cleaned) < 5:
            raise ValueError("Prompt must contain at least 5 characters.")
        return cleaned


class ParameterExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    value: str
    source_reason: str


class ActionExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str
    purpose: str
    risk_level: str
    requires_approval: bool
    policy_note: str


class WorkflowExplanation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    understood_summary: str
    intent_rationale: str
    extracted_parameters: list[ParameterExplanation] = Field(default_factory=list)
    action_rationales: list[ActionExplanation] = Field(default_factory=list)
    risk_level: str
    approval_policy: str
    security_boundaries: list[str] = Field(default_factory=list)
    potential_failure_modes: list[str] = Field(default_factory=list)


class WorkflowRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: str
    owner_id: Optional[str] = None
    merchant_account_id: Optional[str] = None
    original_prompt: Optional[str] = None

    intent: IntentType
    description: str
    parameters: IntentParameters
    steps: list[WorkflowStep] = Field(max_length=10)
    confidence: float = Field(ge=0.0, le=1.0)

    status: WorkflowStatus = WorkflowStatus.PENDING_APPROVAL

    requires_user_approval: bool = True
    approval_message: str
    approved_by: Optional[str] = None
    approved_at: Optional[datetime] = None
    approval_id: Optional[str] = None
    approval_payload_hash: Optional[str] = None
    policy_version: Optional[str] = "v1"
    authorized_approver_ids: list[str] = Field(default_factory=list)

    rejection_reason: Optional[str] = None
    rejected_by: Optional[str] = None
    rejected_at: Optional[datetime] = None
    explanation: Optional[WorkflowExplanation] = None

    created_at: datetime
    updated_at: datetime


class WorkflowDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Optional[str] = Field(
        default=None,
        max_length=500,
    )
    expected_payload_hash: Optional[str] = Field(
        default=None,
        min_length=64,
        max_length=64,
    )
    step_up_password: Optional[str] = Field(
        default=None,
        min_length=8,
        max_length=256,
        repr=False,
    )

    @field_validator("reason")
    @classmethod
    def sanitize_reason(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = sanitize_plain_text(value, allow_newlines=False)
        return cleaned or None
