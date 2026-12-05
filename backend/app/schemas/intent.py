from datetime import date, datetime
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

from app.core.sanitization import sanitize_plain_text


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

    @field_validator("prompt")
    @classmethod
    def sanitize_prompt(cls, value: str) -> str:
        cleaned = sanitize_plain_text(value, allow_newlines=True)
        if len(cleaned) < 5:
            raise ValueError("Prompt must contain at least 5 characters.")
        return cleaned


class IntentParameters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Optional[str] = None
    month: Optional[int] = Field(default=None, ge=1, le=12)
    year: Optional[int] = Field(default=None, ge=2000, le=2100)

    order_status: Optional[str] = None
    payment_status: Optional[str] = None
    customer: Optional[str] = Field(default=None, max_length=100)
    transaction_id: Optional[str] = Field(default=None, max_length=40)
    review_note: Optional[str] = Field(default=None, max_length=300)

    payment_id: Optional[str] = Field(default=None, max_length=64)
    refund_id: Optional[str] = Field(default=None, max_length=64)
    order_id: Optional[str] = Field(default=None, max_length=64)
    amount_minor: Optional[int] = Field(default=None, ge=1)
    currency: Optional[str] = Field(default=None, min_length=3, max_length=3)
    target_provider: Optional[str] = Field(default=None, max_length=40)

    date_from: Optional[date] = None
    date_to: Optional[date] = None

    report_type: Optional[str] = None

    @field_validator("date_from", "date_to", mode="before")
    @classmethod
    def validate_iso_date(cls, value):
        if value is None:
            return None

        if isinstance(value, datetime):
            raise ValueError("Dates must use YYYY-MM-DD format.")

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

        value = sanitize_plain_text(value).lower()

        if not value:
            raise ValueError("Parameter values cannot be empty.")

        return value

    @field_validator("customer", "transaction_id", "review_note", "payment_id", "refund_id", "order_id", "target_provider")
    @classmethod
    def sanitize_entity_parameters(cls, value):
        if value is None:
            return None

        cleaned = sanitize_plain_text(value)
        if not cleaned:
            raise ValueError("Parameter values cannot be empty.")

        return cleaned

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value):
        if value is None:
            return None
        cleaned = sanitize_plain_text(value).upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("Currency must be a 3-letter ISO code.")
        return cleaned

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
