from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class RazorpayPayment(BaseModel):
    """Normalized Razorpay Payment resource (amounts in minor currency units, e.g. paise)."""

    model_config = ConfigDict(extra="ignore")

    id: str
    entity: str = "payment"
    amount: int = Field(ge=0)
    currency: str
    status: str
    method: str | None = None
    order_id: str | None = None
    invoice_id: str | None = None
    international: bool | None = None
    amount_refunded: int = Field(default=0, ge=0)
    refund_status: str | None = None
    captured: bool = False
    description: str | None = None
    email: str | None = None
    contact: str | None = None
    fee: int | None = None
    tax: int | None = None
    error_code: str | None = None
    error_description: str | None = None
    error_source: str | None = None
    error_step: str | None = None
    error_reason: str | None = None
    notes: dict[str, Any] = Field(default_factory=dict)
    created_at: int = 0

    @property
    def refundable_amount_minor(self) -> int:
        if not self.captured and self.status not in {"captured"}:
            return 0
        return max(0, self.amount - self.amount_refunded)


class RazorpayRefund(BaseModel):
    """Normalized Razorpay Refund resource."""

    model_config = ConfigDict(extra="ignore")

    id: str
    entity: str = "refund"
    amount: int = Field(ge=0)
    currency: str
    payment_id: str
    notes: dict[str, Any] = Field(default_factory=dict)
    receipt: str | None = None
    acquirer_data: dict[str, Any] = Field(default_factory=dict)
    created_at: int = 0
    batch_id: str | None = None
    status: str
    speed_processed: str | None = None
    speed_requested: str | None = None


class RazorpayOrder(BaseModel):
    """Normalized Razorpay Order resource."""

    model_config = ConfigDict(extra="ignore")

    id: str
    entity: str = "order"
    amount: int = Field(ge=0)
    amount_paid: int = Field(default=0, ge=0)
    amount_due: int = Field(default=0, ge=0)
    currency: str
    receipt: str | None = None
    status: str
    attempts: int = Field(default=0, ge=0)
    notes: dict[str, Any] = Field(default_factory=dict)
    created_at: int = 0


class RazorpaySettlement(BaseModel):
    """Normalized Razorpay Settlement resource."""

    model_config = ConfigDict(extra="ignore")

    id: str
    entity: str = "settlement"
    amount: int
    status: str
    fees: int = 0
    tax: int = 0
    utr: str | None = None
    created_at: int = 0


class RazorpayDispute(BaseModel):
    """Normalized Razorpay Dispute resource."""

    model_config = ConfigDict(extra="ignore")

    id: str
    entity: str = "dispute"
    payment_id: str
    amount: int = Field(ge=0)
    currency: str
    reason_code: str | None = None
    phase: str | None = None
    status: str
    respond_by: int | None = None
    created_at: int = 0


class CapabilityProbeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_id: str
    supported: bool
    status: str
    reason: str


class MerchantCapabilityMatrix(BaseModel):
    model_config = ConfigDict(extra="forbid")

    merchant_account_id: str
    provider: str = "razorpay"
    environment_mode: str
    verified_at: datetime
    capabilities: list[CapabilityProbeResult] = Field(default_factory=list)
    enabled_capability_ids: list[str] = Field(default_factory=list)
