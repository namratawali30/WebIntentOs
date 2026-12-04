from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.intent import (
    IntentParameters,
    IntentType,
    WorkflowStep,
)


class WorkflowStatus(str, Enum):
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class WorkflowPreviewRequest(BaseModel):
    """Request payload for previewing a workflow."""

    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=5, max_length=2000)


class WorkflowRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: str
    owner_id: Optional[str] = None

    intent: IntentType
    description: str
    parameters: IntentParameters
    steps: list[WorkflowStep] = Field(max_length=10)
    confidence: float = Field(ge=0.0, le=1.0)

    status: WorkflowStatus = WorkflowStatus.PENDING_APPROVAL

    requires_user_approval: bool = True
    approval_message: str

    rejection_reason: Optional[str] = None

    created_at: datetime
    updated_at: datetime


class WorkflowDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Optional[str] = Field(
        default=None,
        max_length=500,
    )