
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class IntentType(str, Enum):
    PAYMENT_INVESTIGATION = "payment_investigation"
    ORDER_MANAGEMENT = "order_management"
    OPERATIONAL_REPORTING = "operational_reporting"
    UNSUPPORTED = "unsupported"


class IntentParseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(
        min_length=5,
        max_length=2000,
        description="Natural language instruction from the user",
    )


class IntentParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=2000, le=2100)

    order_status: Optional[str] = None
    payment_status: Optional[str] = None

    date_from: Optional[str] = None
    date_to: Optional[str] = None

    report_type: Optional[str] = None


class WorkflowStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=100)

    description: str = Field(
        min_length=1,
        max_length=300,
    )

    requires_approval: bool = False


class IntentParseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: IntentType

    description: str = Field(
        min_length=1,
        max_length=500,
    )

    parameters: IntentParameters

    steps: list[WorkflowStep] = Field(
        default_factory=list,
        max_length=10,
    )

    confidence: float = Field(
        ge=0.0,
        le=1.0,
    )
