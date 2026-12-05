from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from app.api import integrations as integrations_api
from app.core import auth_dependencies
from app.core.rate_limiter import auth_rate_limiter
from app.discovery.application_discovery import ApplicationDiscoveryService
from app.discovery.state_inspector import PaymentEligibilityReport
from app.integrations.payments.razorpay_capabilities import (
    RAZORPAY_PAYMENTS_READ,
    RAZORPAY_REFUNDS_CREATE,
    RAZORPAY_REFUNDS_READ,
)
from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.intent.constraint_extractor import IntentEntityExtractor, extract_amount_and_currency
from app.intent.objective_model import ObjectiveCategory
from app.main import app
from app.planning.action_graph import PlannedStep
from app.planning.plan_validator import PlanValidationError, PlanValidator
from app.planning.workflow_optimizer import PlannedWorkflow, WorkflowOptimizer
from app.security.credential_vault import CredentialVaultService
from app.storage.platform_store import PlatformStore
from app.storage.user_store import UserStore


def test_entity_and_amount_extraction() -> None:
    assert extract_amount_and_currency("Refund ₹500.50 for payment pay_AbC123456") == (50050, "INR")
    assert extract_amount_and_currency("Refund 25 USD on pay_AbC123456") == (2500, "USD")
    assert extract_amount_and_currency("Capture 7500 paise on pay_AbC123456") == (7500, "INR")

    extractor = IntentEntityExtractor()
    refund_obj = extractor.extract(
        "Issue a refund of ₹250 for Razorpay payment pay_LiveTest12345",
        merchant_account_id="merch_live_1",
    )
    assert refund_obj.objective == ObjectiveCategory.RAZORPAY_REFUND
    assert refund_obj.target_provider == "razorpay"
    assert refund_obj.entities.payment_id == "pay_LiveTest12345"
    assert refund_obj.entities.amount_minor == 25000
    assert refund_obj.entities.currency == "INR"
    assert refund_obj.requires_write is True

    # Destructive or transfer intents remain hard-blocked even with merchant context
    blocked = extractor.extract("Transfer funds 5000 INR immediately", merchant_account_id="merch_live_1")
    assert blocked.objective == ObjectiveCategory.UNSUPPORTED

    # Refund without Razorpay target stays blocked on mock_operations
    blocked_mock = extractor.extract("Issue a refund for order #123")
    assert blocked_mock.objective == ObjectiveCategory.UNSUPPORTED


def test_dag_shortest_path_optimization_and_plan_validator() -> None:
    extractor = IntentEntityExtractor()
    optimizer = WorkflowOptimizer()
    validator = PlanValidator()

    refund_obj = extractor.extract(
        "Refund 100 INR on pay_Valid000001",
        merchant_account_id="merch_1",
    )
    caps = {RAZORPAY_PAYMENTS_READ, RAZORPAY_REFUNDS_READ, RAZORPAY_REFUNDS_CREATE}

    # Without pre-verified state, optimizer builds full 3-step dependency chain
    cold_plan = optimizer.plan_shortest_valid_workflow(
        objective=refund_obj,
        enabled_capabilities=caps,
        initial_facts=set(),
    )
    assert [s.action_id for s in cold_plan.steps] == [
        "razorpay_fetch_payment",
        "razorpay_list_payment_refunds",
        "razorpay_create_refund",
    ]
    assert cold_plan.requires_approval is True
    validator.validate(plan=cold_plan, objective=refund_obj, enabled_capabilities=caps)

    # With live pre-state already verified, optimizer picks shortest 1-step path
    warm_plan = optimizer.plan_shortest_valid_workflow(
        objective=refund_obj,
        enabled_capabilities=caps,
        initial_facts={"razorpay_payment_loaded", "razorpay_refund_balance_verified"},
    )
    assert [s.action_id for s in warm_plan.steps] == ["razorpay_create_refund"]
    assert warm_plan.total_estimated_ms < cold_plan.total_estimated_ms

    # Missing required capability blocks planning
    with pytest.raises(PermissionError, match="not enabled"):
        optimizer.plan_shortest_valid_workflow(
            objective=refund_obj,
            enabled_capabilities={RAZORPAY_PAYMENTS_READ, RAZORPAY_REFUNDS_READ},
        )

    # PlanValidator catches cycles
    cyclic = PlannedWorkflow(
        objective=ObjectiveCategory.RAZORPAY_REFUND,
        target_provider="razorpay",
        goal_fact="razorpay_refund_created",
        steps=[
            PlannedStep(
                action_id="razorpay_fetch_payment",
                provider="razorpay",
                required_capability=RAZORPAY_PAYMENTS_READ,
                description="a",
                requires_approval=False,
                risk_level="read_only",
                estimated_latency_ms=100,
                depends_on=["razorpay_list_payment_refunds"],
                rationale="cycle",
            ),
            PlannedStep(
                action_id="razorpay_list_payment_refunds",
                provider="razorpay",
                required_capability=RAZORPAY_REFUNDS_READ,
                description="b",
                requires_approval=False,
                risk_level="read_only",
                estimated_latency_ms=100,
                depends_on=["razorpay_fetch_payment"],
                rationale="cycle",
            ),
        ],
        optimization_summary="bad",
    )
    with pytest.raises(PlanValidationError, match="cycle"):
        validator.validate(plan=cyclic, objective=refund_obj, enabled_capabilities=caps)


def test_dynamic_planning_endpoint_respects_live_state_and_capabilities(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth_rate_limiter.reset()
    u_store = UserStore(database_path=str(tmp_path / "users.db"))
    p_store = PlatformStore(database_path=str(tmp_path / "platform.db"))
    v_service = CredentialVaultService(store=p_store)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in {"/v1/payments", "/v1/refunds", "/v1/orders"}:
            return httpx.Response(200, json={"items": []})
        if path in {"/v1/settlements", "/v1/disputes"}:
            return httpx.Response(403, json={"error": {"code": "DISABLED", "description": "Disabled"}})
        if path == "/v1/payments/pay_Eligible001":
            return httpx.Response(
                200,
                json={
                    "id": "pay_Eligible001",
                    "amount": 100000,
                    "currency": "INR",
                    "status": "captured",
                    "captured": True,
                    "amount_refunded": 25000,
                    "created_at": 1764900000,
                },
            )
        if path == "/v1/payments/pay_Eligible001/refunds":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "description": "Missing"}})

    d_service = ApplicationDiscoveryService(
        store=p_store,
        vault_service=v_service,
        connector_factory=lambda **kw: RazorpayConnector(**kw, transport=httpx.MockTransport(mock_handler)),
    )

    monkeypatch.setattr(auth_dependencies, "user_store", u_store)
    monkeypatch.setattr(integrations_api, "platform_store", p_store)
    monkeypatch.setattr(integrations_api, "vault_service", v_service)
    monkeypatch.setattr(integrations_api, "discovery_service", d_service)

    client = TestClient(app)
    client.post("/api/auth/register", json={"email": "planner@example.com", "password": "StrongPassword123!"})
    tok = client.post(
        "/api/auth/login", json={"email": "planner@example.com", "password": "StrongPassword123!"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    merchant_id = client.post(
        "/api/merchants",
        json={"display_name": "Planner Live Merchant", "environment_mode": "live"},
        headers=headers,
    ).json()["merchant_account_id"]

    client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay",
        json={"key_id": "rzp_live_PlannerKey1234", "key_secret": "PlannerSecretValue12345"},
        headers=headers,
    )

    # Probe capabilities + inspect single payment plan
    inspect_plan = client.post(
        "/api/workflows/plan",
        json={
            "prompt": "Inspect Razorpay payment pay_Eligible001 details and refunds",
            "merchant_account_id": merchant_id,
            "refresh_capabilities": True,
        },
        headers=headers,
    )
    assert inspect_plan.status_code == 200
    assert [s["action_id"] for s in inspect_plan.json()["plan"]["steps"]] == [
        "razorpay_fetch_payment",
        "razorpay_list_payment_refunds",
    ]

    # Eligible refund ₹500 (50000 <= 75000 remaining) succeeds with shortest path
    refund_ok = client.post(
        "/api/workflows/plan",
        json={
            "prompt": "Refund ₹500 on payment pay_Eligible001",
            "merchant_account_id": merchant_id,
        },
        headers=headers,
    )
    assert refund_ok.status_code == 200
    assert [s["action_id"] for s in refund_ok.json()["plan"]["steps"]] == ["razorpay_create_refund"]
    assert refund_ok.json()["plan"]["requires_approval"] is True

    # Excess refund ₹900 (90000 > 75000 remaining) blocked BEFORE execution with 422
    refund_excess = client.post(
        "/api/workflows/plan",
        json={
            "prompt": "Refund ₹900 on payment pay_Eligible001",
            "merchant_account_id": merchant_id,
        },
        headers=headers,
    )
    assert refund_excess.status_code == 422
    assert "exceeds" in refund_excess.json()["detail"]
