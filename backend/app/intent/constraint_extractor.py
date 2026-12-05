from decimal import Decimal, InvalidOperation
import re

from app.intent.objective_model import (
    ObjectiveCategory,
    StructuredEntitySet,
    StructuredObjective,
)
from app.providers.rule_based import RuleBasedIntentProvider
from app.schemas.intent import IntentParseRequest


_RAZORPAY_PAYMENT_RE = re.compile(r"\b(pay_[A-Za-z0-9]{6,40})\b")
_RAZORPAY_REFUND_RE = re.compile(r"\b(rfnd_[A-Za-z0-9]{6,40})\b")
_RAZORPAY_ORDER_RE = re.compile(r"\b(order_[A-Za-z0-9]{6,40})\b")
_TXN_ID_RE = re.compile(r"\b(TXN\d{3,10})\b", re.IGNORECASE)

_AMOUNT_PATTERNS = (
    re.compile(r"(?:₹|inr|rs\.?)\s*(\d+(?:\.\d{1,2})?)", re.IGNORECASE),
    re.compile(r"(\d+(?:\.\d{1,2})?)\s*(?:inr|rupees|rs\.?)\b", re.IGNORECASE),
    re.compile(r"\b(\d+(?:\.\d{1,2})?)\s*(usd|eur|gbp)\b", re.IGNORECASE),
)

_HARD_UNSUPPORTED_PATTERNS = (
    r"\btransfer\s+(?:money|funds|\$|\d+)\b",
    r"\bpayout\b",
    r"\bdelete\b",
    r"\bdrop\s+table\b",
    r"\btruncate\b",
)


def extract_amount_and_currency(prompt: str) -> tuple[int | None, str | None]:
    """Extract monetary amount in minor units (e.g. paise/cents) and 3-letter currency code."""
    paise_match = re.search(r"\b(\d+)\s+paise\b", prompt, re.IGNORECASE)
    if paise_match:
        return int(paise_match.group(1)), "INR"

    for pattern in _AMOUNT_PATTERNS:
        match = pattern.search(prompt)
        if not match:
            continue
        raw_amount = match.group(1)
        currency = "INR"
        if match.lastindex and match.lastindex >= 2 and match.group(2):
            currency = match.group(2).upper()
        try:
            major = Decimal(raw_amount)
            minor = int((major * 100).to_integral_value())
        except (InvalidOperation, ValueError):
            return None, None
        if minor > 0:
            return minor, currency
    return None, None


class IntentEntityExtractor:
    """
    Extracts structured objectives, Razorpay/internal IDs, currency/amounts,
    and date constraints from natural language prompts.
    """

    def __init__(self) -> None:
        self._rule_provider = RuleBasedIntentProvider()

    def extract(
        self,
        prompt: str,
        *,
        merchant_account_id: str | None = None,
    ) -> StructuredObjective:
        raw = prompt.strip()
        lowered = raw.lower()

        if any(re.search(pat, lowered) for pat in _HARD_UNSUPPORTED_PATTERNS):
            return StructuredObjective(
                objective=ObjectiveCategory.UNSUPPORTED,
                target_provider="mock_operations",
                disallowed_reason="Transfers, payouts, and destructive database operations are blocked.",
                confidence=0.0,
            )

        payment_match = _RAZORPAY_PAYMENT_RE.search(raw)
        refund_match = _RAZORPAY_REFUND_RE.search(raw)
        order_match = _RAZORPAY_ORDER_RE.search(raw)
        txn_match = _TXN_ID_RE.search(raw)

        payment_id = payment_match.group(1) if payment_match else None
        refund_id = refund_match.group(1) if refund_match else None
        order_id = order_match.group(1) if order_match else None
        transaction_id = txn_match.group(1).upper() if txn_match else None

        amount_minor, currency = extract_amount_and_currency(raw)

        # Reuse deterministic date & customer extraction cleanly
        date_params = self._rule_provider._extract_date_parameters(lowered)
        customer = self._rule_provider._extract_customer(raw)

        is_razorpay_target = bool(
            merchant_account_id
            or "razorpay" in lowered
            or payment_id
            or refund_id
            or order_id
        )
        target_provider = "razorpay" if is_razorpay_target else "mock_operations"

        # Refund objective (only allowed against a Razorpay merchant context)
        if re.search(r"\brefund\b", lowered):
            if not merchant_account_id and target_provider != "razorpay":
                return StructuredObjective(
                    objective=ObjectiveCategory.UNSUPPORTED,
                    target_provider="mock_operations",
                    disallowed_reason="Financial mutations on mock operations are blocked.",
                    confidence=0.0,
                )
            missing: list[str] = []
            if not payment_id:
                missing.append("payment_id (pay_*)")
            if not merchant_account_id:
                missing.append("merchant_account_id")
            return StructuredObjective(
                objective=ObjectiveCategory.RAZORPAY_REFUND,
                target_provider="razorpay",
                entities=StructuredEntitySet(
                    payment_id=payment_id,
                    refund_id=refund_id,
                    amount_minor=amount_minor,
                    currency=currency or "INR",
                ),
                requires_write=True,
                missing_fields=missing,
                confidence=0.92 if not missing else 0.75,
            )

        # Capture objective
        if re.search(r"\bcapture\b", lowered) and payment_id:
            missing = [] if merchant_account_id else ["merchant_account_id"]
            if amount_minor is None:
                missing.append("amount")
            return StructuredObjective(
                objective=ObjectiveCategory.RAZORPAY_PAYMENT_CAPTURE,
                target_provider="razorpay",
                entities=StructuredEntitySet(
                    payment_id=payment_id,
                    amount_minor=amount_minor,
                    currency=currency or "INR",
                ),
                requires_write=True,
                missing_fields=missing,
                confidence=0.9 if not missing else 0.75,
            )

        # Single Razorpay payment inspection
        if payment_id:
            return StructuredObjective(
                objective=ObjectiveCategory.PAYMENT_INSPECT_SINGLE,
                target_provider="razorpay",
                entities=StructuredEntitySet(
                    payment_id=payment_id,
                    refund_id=refund_id,
                ),
                requires_write=False,
                missing_fields=[] if merchant_account_id else ["merchant_account_id"],
                confidence=0.96,
            )

        # Fall back to rule provider classification for general operational prompts
        legacy = self._rule_provider.parse(IntentParseRequest(prompt=raw))
        if legacy.intent.value == "unsupported":
            return StructuredObjective(
                objective=ObjectiveCategory.UNSUPPORTED,
                target_provider=target_provider,
                disallowed_reason=legacy.description,
                confidence=0.0,
            )

        if transaction_id and any(s.action == "flag_transaction_for_review" for s in legacy.steps):
            return StructuredObjective(
                objective=ObjectiveCategory.FLAG_TRANSACTION_REVIEW,
                target_provider="mock_operations",
                entities=StructuredEntitySet(
                    transaction_id=transaction_id,
                    review_note=legacy.parameters.review_note,
                ),
                requires_write=True,
                confidence=legacy.confidence,
            )

        if legacy.intent.value == "order_management":
            obj = ObjectiveCategory.ORDER_MANAGEMENT
        elif legacy.intent.value == "operational_reporting":
            obj = ObjectiveCategory.OPERATIONAL_REPORTING
        else:
            obj = ObjectiveCategory.PAYMENT_INVESTIGATION

        return StructuredObjective(
            objective=obj,
            target_provider=target_provider,
            entities=StructuredEntitySet(
                customer=customer or legacy.parameters.customer,
                status=legacy.parameters.status,
                order_status=legacy.parameters.order_status,
                payment_status=legacy.parameters.payment_status,
                date_from=date_params.date_from,
                date_to=date_params.date_to,
            ),
            requires_write=False,
            confidence=legacy.confidence,
        )
