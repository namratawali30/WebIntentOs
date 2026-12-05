import logging
import re
import time
from typing import Any

import httpx

from app.schemas.governance import EnvironmentMode
from app.integrations.payments.razorpay_errors import (
    RazorpayError,
    RazorpayTransientError,
    RazorpayValidationError,
    classify_razorpay_http_error,
)
from app.integrations.payments.razorpay_schemas import (
    RazorpayDispute,
    RazorpayOrder,
    RazorpayPayment,
    RazorpayRefund,
    RazorpaySettlement,
)
from app.security.redaction import SensitiveDataLogFilter, mask_razorpay_key_id, redact_text


logger = logging.getLogger(__name__)
if not any(isinstance(f, SensitiveDataLogFilter) for f in logger.filters):
    logger.addFilter(SensitiveDataLogFilter())

DEFAULT_RAZORPAY_BASE_URL = "https://api.razorpay.com/v1"
_SAFE_RESOURCE_ID_RE = re.compile(r"^[A-Za-z0-9_]{6,64}$")


def _validate_resource_id(resource_id: str, expected_prefix: str, label: str) -> str:
    cleaned = resource_id.strip()
    if not cleaned.startswith(expected_prefix) or not _SAFE_RESOURCE_ID_RE.match(cleaned):
        raise RazorpayValidationError(
            f"Invalid {label} identifier format.",
            code="invalid_resource_id",
            http_status=400,
        )
    return cleaned


class RazorpayConnector:
    """
    Production Razorpay REST API v1 client using HTTPS Basic Auth.

    Security invariants:
    - Enforces HTTPS base URL and TLS certificate verification.
    - Enforces strict live vs. test key prefix separation against environment_mode.
    - Never exposes or logs credentials or HTTP Basic Auth headers.
    - Retries ONLY safe idempotent GET calls on transient errors.
    - Never auto-retries POST/write calls on network/5xx ambiguity (sets uncertain_outcome=True).
    """

    def __init__(
        self,
        *,
        key_id: str,
        key_secret: str,
        environment_mode: EnvironmentMode = EnvironmentMode.LIVE,
        base_url: str = DEFAULT_RAZORPAY_BASE_URL,
        timeout_seconds: float = 10.0,
        max_get_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        cleaned_base = base_url.rstrip("/")
        if not cleaned_base.startswith("https://"):
            raise ValueError("Razorpay base_url must use HTTPS.")

        cleaned_id = key_id.strip()
        cleaned_secret = key_secret.strip()
        if environment_mode == EnvironmentMode.LIVE and not cleaned_id.startswith("rzp_live_"):
            raise ValueError("Live Razorpay connector requires an rzp_live_* key_id.")
        if environment_mode == EnvironmentMode.TEST and not cleaned_id.startswith("rzp_test_"):
            raise ValueError("Test Razorpay connector requires an rzp_test_* key_id.")
        if not cleaned_secret:
            raise ValueError("Razorpay key_secret must not be empty.")

        self.environment_mode = environment_mode
        self.key_id_masked = mask_razorpay_key_id(cleaned_id)
        self._key_id = cleaned_id
        self._key_secret = cleaned_secret
        self.base_url = cleaned_base
        self.max_get_retries = max(0, min(3, max_get_retries))
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds))
        self._transport = transport

    def __repr__(self) -> str:
        return (
            f"RazorpayConnector(mode={self.environment_mode.value!r}, "
            f"key_id={self.key_id_masked!r}, base_url={self.base_url!r})"
        )

    def _build_client(self) -> httpx.Client:
        kwargs: dict[str, Any] = {
            "base_url": self.base_url,
            "auth": (self._key_id, self._key_secret),
            "timeout": self._timeout,
            "verify": True,
            "headers": {
                "Accept": "application/json",
                "User-Agent": "WebIntentOS-RazorpayConnector/1.0",
            },
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.Client(**kwargs)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        normalized_method = method.strip().upper()
        is_get = normalized_method == "GET"
        attempts = (self.max_get_retries + 1) if is_get else 1

        last_exc: RazorpayError | None = None
        for attempt in range(attempts):
            try:
                with self._build_client() as client:
                    response = client.request(
                        normalized_method,
                        path,
                        params=params,
                        json=json_body,
                        headers=extra_headers,
                    )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                safe_detail = redact_text(str(exc))
                err = RazorpayTransientError(
                    f"Razorpay transport failure during {normalized_method} {path}: {safe_detail}",
                    code="transport_error",
                    retryable_on_get=is_get,
                    uncertain_outcome=not is_get,
                )
                last_exc = err
                if is_get and attempt < attempts - 1:
                    time.sleep(0.15 * (attempt + 1))
                    continue
                raise err from exc

            payload: dict[str, Any] | None = None
            try:
                parsed = response.json()
                if isinstance(parsed, dict):
                    payload = parsed
            except Exception:
                payload = None

            if 200 <= response.status_code < 300:
                if payload is None:
                    raise RazorpayTransientError(
                        f"Unexpected non-JSON response from Razorpay on {path}.",
                        code="invalid_json_response",
                        http_status=response.status_code,
                        retryable_on_get=is_get,
                        uncertain_outcome=not is_get,
                    )
                return payload

            mapped_err = classify_razorpay_http_error(
                status_code=response.status_code,
                payload=payload,
                method=normalized_method,
                retry_after_header=response.headers.get("Retry-After"),
            )
            last_exc = mapped_err
            if is_get and mapped_err.retryable_on_get and attempt < attempts - 1:
                time.sleep(0.15 * (attempt + 1))
                continue
            raise mapped_err

        assert last_exc is not None
        raise last_exc

    # ------------------------------------------------------------------
    # Read-Only Payment & Operational Inspection Operations
    # ------------------------------------------------------------------

    def list_payments(
        self,
        *,
        count: int = 20,
        skip: int = 0,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[RazorpayPayment]:
        params: dict[str, Any] = {
            "count": max(1, min(100, count)),
            "skip": max(0, skip),
        }
        if from_ts is not None:
            params["from"] = int(from_ts)
        if to_ts is not None:
            params["to"] = int(to_ts)
        data = self._request("GET", "/payments", params=params)
        items = data.get("items", [])
        return [RazorpayPayment.model_validate(item) for item in items]

    def get_payment(self, payment_id: str) -> RazorpayPayment:
        safe_id = _validate_resource_id(payment_id, "pay_", "payment_id")
        data = self._request("GET", f"/payments/{safe_id}")
        return RazorpayPayment.model_validate(data)

    def list_payment_refunds(
        self,
        payment_id: str,
        *,
        count: int = 20,
        skip: int = 0,
    ) -> list[RazorpayRefund]:
        safe_id = _validate_resource_id(payment_id, "pay_", "payment_id")
        data = self._request(
            "GET",
            f"/payments/{safe_id}/refunds",
            params={"count": max(1, min(100, count)), "skip": max(0, skip)},
        )
        return [RazorpayRefund.model_validate(item) for item in data.get("items", [])]

    def list_refunds(
        self,
        *,
        count: int = 20,
        skip: int = 0,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[RazorpayRefund]:
        params: dict[str, Any] = {
            "count": max(1, min(100, count)),
            "skip": max(0, skip),
        }
        if from_ts is not None:
            params["from"] = int(from_ts)
        if to_ts is not None:
            params["to"] = int(to_ts)
        data = self._request("GET", "/refunds", params=params)
        return [RazorpayRefund.model_validate(item) for item in data.get("items", [])]

    def get_refund(self, refund_id: str) -> RazorpayRefund:
        safe_id = _validate_resource_id(refund_id, "rfnd_", "refund_id")
        data = self._request("GET", f"/refunds/{safe_id}")
        return RazorpayRefund.model_validate(data)

    def list_orders(
        self,
        *,
        count: int = 20,
        skip: int = 0,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[RazorpayOrder]:
        params: dict[str, Any] = {
            "count": max(1, min(100, count)),
            "skip": max(0, skip),
        }
        if from_ts is not None:
            params["from"] = int(from_ts)
        if to_ts is not None:
            params["to"] = int(to_ts)
        data = self._request("GET", "/orders", params=params)
        return [RazorpayOrder.model_validate(item) for item in data.get("items", [])]

    def get_order(self, order_id: str) -> RazorpayOrder:
        safe_id = _validate_resource_id(order_id, "order_", "order_id")
        data = self._request("GET", f"/orders/{safe_id}")
        return RazorpayOrder.model_validate(data)

    def list_settlements(
        self,
        *,
        count: int = 20,
        skip: int = 0,
        from_ts: int | None = None,
        to_ts: int | None = None,
    ) -> list[RazorpaySettlement]:
        params: dict[str, Any] = {
            "count": max(1, min(100, count)),
            "skip": max(0, skip),
        }
        if from_ts is not None:
            params["from"] = int(from_ts)
        if to_ts is not None:
            params["to"] = int(to_ts)
        data = self._request("GET", "/settlements", params=params)
        return [RazorpaySettlement.model_validate(item) for item in data.get("items", [])]

    def list_disputes(self, *, count: int = 20, skip: int = 0) -> list[RazorpayDispute]:
        data = self._request(
            "GET",
            "/disputes",
            params={"count": max(1, min(100, count)), "skip": max(0, skip)},
        )
        return [RazorpayDispute.model_validate(item) for item in data.get("items", [])]

    # ------------------------------------------------------------------
    # State-Changing Write Operations (never auto-retried on ambiguity)
    # ------------------------------------------------------------------

    def create_refund(
        self,
        *,
        payment_id: str,
        amount_minor: int | None = None,
        speed: str = "normal",
        receipt: str | None = None,
        notes: dict[str, str] | None = None,
        idempotency_key: str | None = None,
    ) -> RazorpayRefund:
        safe_id = _validate_resource_id(payment_id, "pay_", "payment_id")
        body: dict[str, Any] = {"speed": speed}
        if amount_minor is not None:
            if amount_minor <= 0:
                raise RazorpayValidationError(
                    "Refund amount must be positive.",
                    code="invalid_refund_amount",
                    http_status=400,
                )
            body["amount"] = int(amount_minor)
        if receipt:
            body["receipt"] = receipt[:40]
        if notes:
            body["notes"] = dict(notes)

        headers = {"X-Idempotency-Key": idempotency_key} if idempotency_key else None
        data = self._request(
            "POST",
            f"/payments/{safe_id}/refund",
            json_body=body,
            extra_headers=headers,
        )
        return RazorpayRefund.model_validate(data)

    def capture_payment(
        self,
        *,
        payment_id: str,
        amount_minor: int,
        currency: str,
        idempotency_key: str | None = None,
    ) -> RazorpayPayment:
        safe_id = _validate_resource_id(payment_id, "pay_", "payment_id")
        if amount_minor <= 0:
            raise RazorpayValidationError(
                "Capture amount must be positive.",
                code="invalid_capture_amount",
                http_status=400,
            )
        headers = {"X-Idempotency-Key": idempotency_key} if idempotency_key else None
        data = self._request(
            "POST",
            f"/payments/{safe_id}/capture",
            json_body={
                "amount": int(amount_minor),
                "currency": currency.strip().upper(),
            },
            extra_headers=headers,
        )
        return RazorpayPayment.model_validate(data)
