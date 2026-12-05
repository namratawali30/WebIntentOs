import logging
import re
from typing import Any


REDACTED_VALUE = "[REDACTED]"

SENSITIVE_KEY_FRAGMENTS = (
    "secret",
    "password",
    "token",
    "authorization",
    "api_key",
    "apikey",
    "encrypted_credentials",
    "webhook_secret",
    "signature",
    "passphrase",
    "private_key",
    "access_key",
    "credential",
)

_RAZORPAY_KEY_RE = re.compile(r"\b(rzp_(?:live|test)_)([A-Za-z0-9]{4,})\b")
_BASIC_AUTH_RE = re.compile(r"(?i)\bBasic\s+[A-Za-z0-9+/=]{8,}")
_BEARER_AUTH_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+/=]{8,}")
_KV_SECRET_RE = re.compile(
    r"(?i)(key_secret|webhook_secret|api_secret|password|authorization)\s*([:=])\s*['\"]?([^\s,'\"}{]+)['\"]?"
)


def mask_razorpay_key_id(key_id: str) -> str:
    """Mask a Razorpay key_id preserving prefix and last 4 characters."""
    cleaned = key_id.strip()
    if len(cleaned) <= 13:
        return f"{cleaned[:9]}****"
    return f"{cleaned[:9]}****{cleaned[-4:]}"


def redact_text(value: str) -> str:
    """Scrub Razorpay keys, auth headers, and secret key-value pairs from text."""
    if not value:
        return value

    scrubbed = _BASIC_AUTH_RE.sub(f"Basic {REDACTED_VALUE}", value)
    scrubbed = _BEARER_AUTH_RE.sub(f"Bearer {REDACTED_VALUE}", scrubbed)
    scrubbed = _RAZORPAY_KEY_RE.sub(
        lambda m: f"{m.group(1)}****{m.group(2)[-4:]}",
        scrubbed,
    )
    scrubbed = _KV_SECRET_RE.sub(
        lambda m: f"{m.group(1)}{m.group(2)}{REDACTED_VALUE}",
        scrubbed,
    )
    return scrubbed


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    return any(fragment in lowered for fragment in SENSITIVE_KEY_FRAGMENTS)


def redact_value(value: Any, *, key_name: str | None = None) -> Any:
    """Recursively redact sensitive fields and credential strings inside nested structures."""
    if key_name and _is_sensitive_key(key_name):
        if key_name.lower() in {"key_id_masked", "credential_fingerprint"}:
            return value
        return REDACTED_VALUE

    if isinstance(value, dict):
        return {
            str(k): redact_value(v, key_name=str(k))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_value(item) for item in value)
    if isinstance(value, str):
        return redact_text(value)
    return value


class SensitiveDataLogFilter(logging.Filter):
    """Logging filter that scrubs credentials from formatted log messages."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            formatted = record.getMessage()
            record.msg = redact_text(formatted)
            record.args = ()
        except Exception:
            if isinstance(record.msg, str):
                record.msg = redact_text(record.msg)
            if isinstance(record.args, tuple):
                record.args = tuple(redact_value(arg) for arg in record.args)
            elif isinstance(record.args, dict):
                record.args = redact_value(record.args)
        return True
