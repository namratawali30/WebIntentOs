from typing import Any

from app.security.redaction import redact_text


class RazorpayError(Exception):
    """Base error for Razorpay API operations with secret-scrubbed messaging."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "razorpay_error",
        http_status: int | None = None,
        retryable_on_get: bool = False,
        uncertain_outcome: bool = False,
    ) -> None:
        self.code = code
        self.http_status = http_status
        self.retryable_on_get = retryable_on_get
        self.uncertain_outcome = uncertain_outcome
        super().__init__(redact_text(message))


class RazorpayAuthError(RazorpayError):
    """Authentication failed (HTTP 401) or credentials rejected."""


class RazorpayFeatureDisabledError(RazorpayError):
    """Endpoint or capability is not permitted/enabled for this merchant account."""


class RazorpayNotFoundError(RazorpayError):
    """Requested Razorpay resource (payment, refund, order, etc.) does not exist."""


class RazorpayRateLimitError(RazorpayError):
    """Razorpay API rate limit exceeded (HTTP 429)."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: int = 2,
        uncertain_outcome: bool = False,
    ) -> None:
        self.retry_after_seconds = max(1, retry_after_seconds)
        super().__init__(
            message,
            code="rate_limit_exceeded",
            http_status=429,
            retryable_on_get=True,
            uncertain_outcome=uncertain_outcome,
        )


class RazorpayValidationError(RazorpayError):
    """Invalid input parameter or Razorpay business-state constraint violation."""


class RazorpayTransientError(RazorpayError):
    """Transient 5xx/timeout/network failure; writes marked uncertain_outcome=True."""


def classify_razorpay_http_error(
    *,
    status_code: int,
    payload: dict[str, Any] | None,
    method: str,
    retry_after_header: str | None = None,
) -> RazorpayError:
    """Map an HTTP response from Razorpay v1 REST API into normalized exception types."""
    error_obj = payload.get("error", {}) if isinstance(payload, dict) else {}
    if not isinstance(error_obj, dict):
        error_obj = {}

    rzp_code = str(error_obj.get("code") or f"http_{status_code}")
    description = redact_text(
        str(error_obj.get("description") or f"Razorpay request failed with HTTP {status_code}.")
    )
    is_write = method.strip().upper() not in {"GET", "HEAD", "OPTIONS"}

    if status_code == 401:
        return RazorpayAuthError(
            description,
            code=rzp_code,
            http_status=401,
        )
    if status_code == 403:
        return RazorpayFeatureDisabledError(
            description,
            code=rzp_code,
            http_status=403,
        )
    if status_code == 404:
        return RazorpayNotFoundError(
            description,
            code=rzp_code,
            http_status=404,
        )
    if status_code == 429:
        try:
            retry_after = int(retry_after_header) if retry_after_header else 2
        except ValueError:
            retry_after = 2
        return RazorpayRateLimitError(
            description,
            retry_after_seconds=retry_after,
            uncertain_outcome=is_write,
        )
    if status_code == 400 or status_code == 422:
        return RazorpayValidationError(
            description,
            code=rzp_code,
            http_status=status_code,
        )
    if status_code >= 500:
        return RazorpayTransientError(
            description,
            code=rzp_code,
            http_status=status_code,
            retryable_on_get=not is_write,
            uncertain_outcome=is_write,
        )
    return RazorpayError(
        description,
        code=rzp_code,
        http_status=status_code,
        uncertain_outcome=is_write,
    )
