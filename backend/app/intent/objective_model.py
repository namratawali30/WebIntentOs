from datetime import date
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class ObjectiveCategory(str, Enum):
    PAYMENT_INVESTIGATION = "payment_investigation"
    PAYMENT_INSPECT_SINGLE = "payment_inspect_single"
    ORDER_MANAGEMENT = "order_management"
    OPERATIONAL_REPORTING = "operational_reporting"
    FLAG_TRANSACTION_REVIEW = "flag_transaction_review"
    RAZORPAY_REFUND = "razorpay_refund"
    RAZORPAY_PAYMENT_CAPTURE = "razorpay_payment_capture"
    UNSUPPORTED = "unsupported"


class StructuredEntitySet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payment_id: str | None = None
    refund_id: str | None = None
    order_id: str | None = None
    transaction_id: str | None = None
    customer: str | None = None
    amount_minor: int | None = Field(default=None, ge=1)
    currency: str | None = None
    status: str | None = None
    order_status: str | None = None
    payment_status: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    review_note: str | None = None


class StructuredObjective(BaseModel):
    model_config = ConfigDict(extra="forbid")

    objective: ObjectiveCategory
    target_provider: str
    entities: StructuredEntitySet = Field(default_factory=StructuredEntitySet)
    requires_write: bool = False
    disallowed_reason: str | None = None
    missing_fields: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
