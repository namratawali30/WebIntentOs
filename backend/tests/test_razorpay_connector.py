import base64
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from app.api import integrations as integrations_api
from app.core import auth_dependencies
from app.core.rate_limiter import auth_rate_limiter
from app.discovery.application_discovery import ApplicationDiscoveryService
from app.integrations.payments.razorpay_capabilities import (
    RAZORPAY_ORDERS_READ,
    RAZORPAY_PAYMENTS_CAPTURE,
    RAZORPAY_PAYMENTS_READ,
    RAZORPAY_REFUNDS_CREATE,
    RAZORPAY_REFUNDS_READ,
    RAZORPAY_SETTLEMENTS_READ,
)
from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.integrations.payments.razorpay_errors import (
    RazorpayAuthError,
    RazorpayTransientError,
    RazorpayValidationError,
)
from app.main import app
from app.schemas.governance import EnvironmentMode, IntegrationStatus
from app.security.credential_vault import CredentialVaultService
from app.storage.platform_store import PlatformStore
from app.storage.user_store import UserStore


def test_connector_security_auth_retries_and_no_write_retry() -> None:
    # HTTPS & live/test isolation enforced at construction
    with pytest.raises(ValueError, match="HTTPS"):
        RazorpayConnector(
            key_id="rzp_live_FakeKey123456",
            key_secret="FakeSecretValue123456",
            environment_mode=EnvironmentMode.LIVE,
            base_url="http://api.razorpay.com/v1",
        )
    with pytest.raises(ValueError, match="rzp_live_"):
        RazorpayConnector(
            key_id="rzp_test_FakeKey123456",
            key_secret="FakeSecretValue123456",
            environment_mode=EnvironmentMode.LIVE,
        )

    get_calls = {"count": 0}
    post_calls = {"count": 0}
    seen_auth_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth_headers.append(request.headers.get("Authorization", ""))
        if request.method == "GET" and request.url.path == "/v1/payments":
            get_calls["count"] += 1
            if get_calls["count"] == 1:
                return httpx.Response(503, json={"error": {"code": "SERVER_ERROR", "description": "Busy"}})
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "pay_LiveAbCdEf12345",
                            "amount": 150000,
                            "currency": "INR",
                            "status": "captured",
                            "captured": True,
                            "amount_refunded": 50000,
                            "created_at": 1764900000,
                        }
                    ]
                },
            )
        if request.method == "POST" and request.url.path == "/v1/payments/pay_LiveAbCdEf12345/refund":
            post_calls["count"] += 1
            raise httpx.ReadTimeout("Simulated socket timeout during refund POST")
        return httpx.Response(404, json={"error": {"code": "BAD_REQUEST_ERROR", "description": "Not found"}})

    connector = RazorpayConnector(
        key_id="rzp_live_FakeKey123456",
        key_secret="FakeSecretValue123456",
        environment_mode=EnvironmentMode.LIVE,
        max_get_retries=2,
        transport=httpx.MockTransport(handler),
    )

    # Secret must never leak into repr
    assert "FakeSecretValue123456" not in repr(connector)
    assert "FakeKey123456" not in repr(connector)
    assert "rzp_live_****3456" in repr(connector)

    # Safe idempotent GET retries 503 once and succeeds
    payments = connector.list_payments(count=10)
    assert get_calls["count"] == 2
    assert len(payments) == 1
    assert payments[0].refundable_amount_minor == 100000

    # Verify HTTP Basic Auth header matches base64(key_id:key_secret)
    expected_basic = "Basic " + base64.b64encode(b"rzp_live_FakeKey123456:FakeSecretValue123456").decode("ascii")
    assert seen_auth_headers[0] == expected_basic

    # Path injection / invalid ID format rejected cleanly
    with pytest.raises(RazorpayValidationError, match="Invalid payment_id"):
        connector.get_payment("../admin")

    # Write POST timeout MUST NOT auto-retry and MUST mark uncertain_outcome=True
    with pytest.raises(RazorpayTransientError) as exc_info:
        connector.create_refund(payment_id="pay_LiveAbCdEf12345", amount_minor=50000)
    assert post_calls["count"] == 1
    assert exc_info.value.uncertain_outcome is True


def test_capability_probe_state_inspector_and_discovery_endpoints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth_rate_limiter.reset()
    u_store = UserStore(database_path=str(tmp_path / "users.db"))
    p_store = PlatformStore(database_path=str(tmp_path / "platform.db"))
    v_service = CredentialVaultService(store=p_store)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v1/payments":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "pay_Cap00000000001",
                            "amount": 200000,
                            "currency": "INR",
                            "status": "captured",
                            "captured": True,
                            "amount_refunded": 50000,
                            "method": "upi",
                            "created_at": 1764900000,
                        }
                    ]
                },
            )
        if path == "/v1/refunds":
            return httpx.Response(200, json={"items": []})
        if path == "/v1/orders":
            return httpx.Response(200, json={"items": []})
        if path == "/v1/settlements":
            return httpx.Response(
                403,
                json={"error": {"code": "BAD_REQUEST_ERROR", "description": "Settlements API disabled for account"}},
            )
        if path == "/v1/disputes":
            return httpx.Response(
                403,
                json={"error": {"code": "BAD_REQUEST_ERROR", "description": "Disputes API not enabled"}},
            )
        if path == "/v1/payments/pay_Cap00000000001":
            return httpx.Response(
                200,
                json={
                    "id": "pay_Cap00000000001",
                    "amount": 200000,
                    "currency": "INR",
                    "status": "captured",
                    "captured": True,
                    "amount_refunded": 50000,
                    "created_at": 1764900000,
                },
            )
        if path == "/v1/payments/pay_Cap00000000001/refunds":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "rfnd_Existing00001",
                            "amount": 50000,
                            "currency": "INR",
                            "payment_id": "pay_Cap00000000001",
                            "status": "processed",
                            "created_at": 1764900100,
                        }
                    ]
                },
            )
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
    client.post("/api/auth/register", json={"email": "ops@example.com", "password": "StrongPassword123!"})
    tok = client.post(
        "/api/auth/login", json={"email": "ops@example.com", "password": "StrongPassword123!"}
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    merchant_id = client.post(
        "/api/merchants",
        json={"display_name": "Acme Razorpay Live", "environment_mode": "live"},
        headers=headers,
    ).json()["merchant_account_id"]

    client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay",
        json={"key_id": "rzp_live_ProbeKey999999", "key_secret": "ProbeSecretValue123456"},
        headers=headers,
    )

    # Probe discovers enabled capabilities while cleanly marking 403 disabled endpoints
    probe_resp = client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay/probe",
        headers=headers,
    )
    assert probe_resp.status_code == 200
    enabled = set(probe_resp.json()["enabled_capability_ids"])
    assert RAZORPAY_PAYMENTS_READ in enabled
    assert RAZORPAY_REFUNDS_READ in enabled
    assert RAZORPAY_ORDERS_READ in enabled
    assert RAZORPAY_REFUNDS_CREATE in enabled
    assert RAZORPAY_PAYMENTS_CAPTURE in enabled
    assert RAZORPAY_SETTLEMENTS_READ not in enabled

    # Capabilities cached on public integration view and unified snapshot
    caps_resp = client.get(f"/api/merchants/{merchant_id}/capabilities", headers=headers)
    assert caps_resp.status_code == 200
    cap_ids = {c["capability_id"] for c in caps_resp.json()["capabilities"]}
    assert "mock_ops:transactions:read" in cap_ids
    assert RAZORPAY_PAYMENTS_READ in cap_ids

    # Read live payment list
    list_resp = client.get(f"/api/merchants/{merchant_id}/razorpay/payments?count=5", headers=headers)
    assert list_resp.status_code == 200
    assert list_resp.json()[0]["id"] == "pay_Cap00000000001"

    # Pre-write eligibility verification checks refundable balance
    elig_ok = client.get(
        f"/api/merchants/{merchant_id}/razorpay/payments/pay_Cap00000000001/eligibility?requested_refund_minor=100000",
        headers=headers,
    )
    assert elig_ok.status_code == 200
    assert elig_ok.json()["refundable_amount_minor"] == 150000
    assert elig_ok.json()["eligible_for_refund"] is True
    assert len(elig_ok.json()["existing_refunds"]) == 1

    # Excessive refund fails pre-check cleanly with reason
    elig_too_high = client.get(
        f"/api/merchants/{merchant_id}/razorpay/payments/pay_Cap00000000001/eligibility?requested_refund_minor=175000",
        headers=headers,
    )
    assert elig_too_high.status_code == 200
    assert elig_too_high.json()["eligible_for_refund"] is False
    assert "exceeds" in elig_too_high.json()["disqualification_reason"]

    # Auth failure marks integration status ERROR and returns 502 (not 401 JWT logout!)
    d_service_bad = ApplicationDiscoveryService(
        store=p_store,
        vault_service=v_service,
        connector_factory=lambda **kw: RazorpayConnector(
            **kw,
            transport=httpx.MockTransport(
                lambda req: httpx.Response(
                    401,
                    json={"error": {"code": "BAD_REQUEST_ERROR", "description": "Authentication failed"}},
                )
            ),
        ),
    )
    monkeypatch.setattr(integrations_api, "discovery_service", d_service_bad)
    auth_fail = client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay/probe",
        headers=headers,
    )
    assert auth_fail.status_code == 502
    ints = client.get(f"/api/merchants/{merchant_id}/integrations", headers=headers).json()
    assert ints[0]["status"] == IntegrationStatus.ERROR.value
