from datetime import date
import re
from enum import Enum
from typing import Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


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

    date_from: Optional[date] = None
    date_to: Optional[date] = None

    report_type: Optional[str] = None

    @field_validator("date_from", "date_to", mode="before")
    @classmethod
    def validate_iso_date(cls, value):
        if value is None:
            return None

        if isinstance(value, date):
            return value

        if not isinstance(value, str):
            raise ValueError("Dates must use YYYY-MM-DD format.")

        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Dates must use YYYY-MM-DD format.")

        try:
            return date.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("The supplied date is not a valid calendar date.") from exc

    @field_validator(
        "status",
        "order_status",
        "payment_status",
        "report_type",
    )
    @classmethod
    def normalise_text_parameters(cls, value):
        if value is None:
            return None

        value = value.strip().lower()

        if not value:
            raise ValueError("Parameter values cannot be empty.")

        return value

    @model_validator(mode="after")
    def validate_date_range(self):
        if (self.date_from is None) != (self.date_to is None):
            raise ValueError(
                "Both date_from and date_to must be provided together."
            )

        if (
            self.date_from is not None
            and self.date_to is not None
            and self.date_from > self.date_to
        ):
            raise ValueError(
                "date_from cannot be later than date_to."
            )

        return self


class WorkflowStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=300)
    requires_approval: bool = False


class IntentParseResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: IntentType
    description: str = Field(min_length=1, max_length=500)
    parameters: IntentParameters
    steps: list[WorkflowStep] = Field(
        default_factory=list,
        max_length=10,
    )
    confidence: float = Field(ge=0.0, le=1.0)