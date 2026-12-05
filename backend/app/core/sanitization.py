import re


_XSS_PATTERNS = (
    re.compile(r"<\s*/?\s*(?:script|iframe|object|embed|svg|style)\b", re.IGNORECASE),
    re.compile(r"javascript\s*:", re.IGNORECASE),
    re.compile(r"\bon(?:error|load|click|mouseover|focus|blur|submit)\s*=", re.IGNORECASE),
)


def sanitize_plain_text(value: str, *, allow_newlines: bool = False) -> str:
    """Validate and normalize user-supplied plain text against control chars and XSS payloads."""
    if not isinstance(value, str):
        raise ValueError("Input must be text.")

    if "\x00" in value:
        raise ValueError("Input contains invalid null bytes.")

    cleaned = value.strip()

    for ch in cleaned:
        code = ord(ch)
        if code < 32:
            if allow_newlines and ch in ("\n", "\r", "\t"):
                continue
            raise ValueError("Input contains disallowed control characters.")

    for pattern in _XSS_PATTERNS:
        if pattern.search(cleaned):
            raise ValueError("Input contains disallowed HTML or script content.")

    return cleaned
