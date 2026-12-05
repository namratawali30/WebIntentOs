from pydantic import BaseModel, ConfigDict, Field


class ActionNode(BaseModel):
    """Represents a single capability-gated node in the executable action graph."""

    model_config = ConfigDict(extra="forbid")

    action_id: str
    provider: str
    required_capability: str
    depends_on: list[str] = Field(default_factory=list)
    requires_facts: list[str] = Field(default_factory=list)
    produces_facts: list[str] = Field(default_factory=list)
    estimated_latency_ms: int = Field(ge=1)
    risk_weight: int = Field(ge=0)
    risk_level: str
    requires_approval: bool = False
    description: str


class PlannedStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action_id: str
    provider: str
    required_capability: str
    description: str
    requires_approval: bool
    risk_level: str
    estimated_latency_ms: int
    depends_on: list[str] = Field(default_factory=list)
    rationale: str


ACTION_NODES: dict[str, ActionNode] = {
    # ------------------------------------------------------------------
    # Razorpay Production Capabilities
    # ------------------------------------------------------------------
    "razorpay_list_payments": ActionNode(
        action_id="razorpay_list_payments",
        provider="razorpay",
        required_capability="razorpay:payments:read",
        produces_facts=["razorpay_payments_listed"],
        estimated_latency_ms=320,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Fetch payments from live Razorpay API with date/status filters",
    ),
    "razorpay_fetch_payment": ActionNode(
        action_id="razorpay_fetch_payment",
        provider="razorpay",
        required_capability="razorpay:payments:read",
        produces_facts=["razorpay_payment_loaded", "payment_capture_checked"],
        estimated_latency_ms=220,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Fetch target Razorpay payment details and capture status",
    ),
    "razorpay_list_payment_refunds": ActionNode(
        action_id="razorpay_list_payment_refunds",
        provider="razorpay",
        required_capability="razorpay:refunds:read",
        requires_facts=["razorpay_payment_loaded"],
        produces_facts=["razorpay_refund_balance_verified"],
        estimated_latency_ms=240,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Verify existing refunds and remaining refundable balance",
    ),
    "razorpay_create_refund": ActionNode(
        action_id="razorpay_create_refund",
        provider="razorpay",
        required_capability="razorpay:refunds:create",
        requires_facts=["razorpay_payment_loaded", "razorpay_refund_balance_verified"],
        produces_facts=["razorpay_refund_created"],
        estimated_latency_ms=450,
        risk_weight=100,
        risk_level="critical",
        requires_approval=True,
        description="Execute idempotent refund mutation via Razorpay POST /payments/{id}/refund",
    ),
    "razorpay_capture_payment": ActionNode(
        action_id="razorpay_capture_payment",
        provider="razorpay",
        required_capability="razorpay:payments:capture",
        requires_facts=["payment_capture_checked"],
        produces_facts=["razorpay_payment_captured"],
        estimated_latency_ms=420,
        risk_weight=100,
        risk_level="critical",
        requires_approval=True,
        description="Capture authorized Razorpay payment via POST /payments/{id}/capture",
    ),
    "razorpay_list_orders": ActionNode(
        action_id="razorpay_list_orders",
        provider="razorpay",
        required_capability="razorpay:orders:read",
        produces_facts=["razorpay_orders_listed"],
        estimated_latency_ms=300,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Retrieve Razorpay orders from live API",
    ),
    "razorpay_generate_report": ActionNode(
        action_id="razorpay_generate_report",
        provider="razorpay",
        required_capability="razorpay:payments:read",
        requires_facts=["razorpay_payments_listed"],
        produces_facts=["operational_report_ready"],
        estimated_latency_ms=120,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Compile structured summary report from fetched Razorpay records",
    ),
    # ------------------------------------------------------------------
    # Internal Mock Operations Portal (Browser Automation)
    # ------------------------------------------------------------------
    "open_dashboard": ActionNode(
        action_id="open_dashboard",
        provider="mock_operations",
        required_capability="mock_ops:transactions:read",
        produces_facts=["mock_dashboard_open"],
        estimated_latency_ms=450,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Open internal operational dashboard in controlled browser",
    ),
    "filter_transactions": ActionNode(
        action_id="filter_transactions",
        provider="mock_operations",
        required_capability="mock_ops:transactions:read",
        requires_facts=["mock_dashboard_open"],
        produces_facts=["mock_transactions_filtered"],
        estimated_latency_ms=250,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Filter transactions table by status, customer, and date window",
    ),
    "extract_transactions": ActionNode(
        action_id="extract_transactions",
        provider="mock_operations",
        required_capability="mock_ops:transactions:read",
        requires_facts=["mock_transactions_filtered"],
        produces_facts=["mock_transactions_extracted"],
        estimated_latency_ms=180,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Extract matching transaction records and failure reasons from DOM",
    ),
    "generate_report": ActionNode(
        action_id="generate_report",
        provider="mock_operations",
        required_capability="mock_ops:reports:generate",
        requires_facts=["mock_transactions_extracted"],
        produces_facts=["operational_report_ready"],
        estimated_latency_ms=150,
        risk_weight=1,
        risk_level="low_risk",
        requires_approval=False,
        description="Generate structured operational summary report",
    ),
    "filter_orders": ActionNode(
        action_id="filter_orders",
        provider="mock_operations",
        required_capability="mock_ops:orders:read",
        requires_facts=["mock_dashboard_open"],
        produces_facts=["mock_orders_filtered"],
        estimated_latency_ms=250,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Filter orders table by customer, status, and date window",
    ),
    "extract_orders": ActionNode(
        action_id="extract_orders",
        provider="mock_operations",
        required_capability="mock_ops:orders:read",
        requires_facts=["mock_orders_filtered"],
        produces_facts=["mock_orders_extracted"],
        estimated_latency_ms=180,
        risk_weight=1,
        risk_level="read_only",
        requires_approval=False,
        description="Extract matching order rows from DOM",
    ),
    "flag_transaction_for_review": ActionNode(
        action_id="flag_transaction_for_review",
        provider="mock_operations",
        required_capability="mock_ops:transactions:flag_review",
        requires_facts=["mock_dashboard_open"],
        produces_facts=["mock_transaction_flagged"],
        estimated_latency_ms=350,
        risk_weight=50,
        risk_level="high_impact",
        requires_approval=True,
        description="Flag target transaction for human operational review and verify persistence",
    ),
}
