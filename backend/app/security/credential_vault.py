import base64
from datetime import datetime, timezone
import hashlib
import json
import os
import re
from typing import Any
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core.security import get_secret_key
from app.schemas.governance import (
    EnvironmentMode,
    IntegrationProvider,
    IntegrationPublicView,
    IntegrationRecord,
    IntegrationStatus,
    MerchantAccountRecord,
    MerchantAccountStatus,
)
from app.security.redaction import mask_razorpay_key_id
from app.storage.platform_store import PlatformStore, integration_to_public_view


_VAULT_FORMAT_PREFIX = "v1:"
_KEY_ID_PATTERN = re.compile(r"^rzp_(live|test)_[A-Za-z0-9]{8,48}$")


class CredentialVaultError(ValueError):
    """Raised on credential validation, environment mismatch, or decryption errors."""


def _is_production_env() -> bool:
    return os.getenv("WEBINTENTOS_ENV", "development").strip().lower() == "production"


def _derive_vault_aes_key() -> bytes:
    """
    Derive a 256-bit AES-GCM key via HKDF-SHA256.

    Production deployments require an explicit WEBINTENTOS_VAULT_MASTER_KEY
    distinct from the JWT signing secret.
    """
    master_key = os.getenv("WEBINTENTOS_VAULT_MASTER_KEY", "").strip()
    jwt_secret = get_secret_key()

    if _is_production_env():
        if not master_key or len(master_key) < 32:
            raise RuntimeError(
                "WEBINTENTOS_VAULT_MASTER_KEY must be configured with at least 32 "
                "characters in production mode."
            )
        if master_key == jwt_secret:
            raise RuntimeError(
                "WEBINTENTOS_VAULT_MASTER_KEY must be distinct from WEBINTENTOS_SECRET_KEY."
            )
        ikm = master_key.encode("utf-8")
    else:
        ikm = (master_key if len(master_key) >= 32 else jwt_secret).encode("utf-8")

    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"webintentos-credential-vault-v1",
        info=b"aes-256-gcm-merchant-credentials",
    )
    return hkdf.derive(ikm)


def _build_aad(
    *,
    owner_id: str,
    merchant_account_id: str,
    provider: IntegrationProvider,
    environment_mode: EnvironmentMode,
) -> bytes:
    aad_payload = f"{owner_id}|{merchant_account_id}|{provider.value}|{environment_mode.value}"
    return aad_payload.encode("utf-8")


def seal_payload(
    payload: dict[str, Any],
    *,
    owner_id: str,
    merchant_account_id: str,
    provider: IntegrationProvider,
    environment_mode: EnvironmentMode,
) -> str:
    """Encrypt a credential payload with AES-256-GCM bound to tenant/provider/mode AAD."""
    key = _derive_vault_aes_key()
    nonce = os.urandom(12)
    aad = _build_aad(
        owner_id=owner_id,
        merchant_account_id=merchant_account_id,
        provider=provider,
        environment_mode=environment_mode,
    )
    plaintext = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
    token = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
    return f"{_VAULT_FORMAT_PREFIX}{token}"


def unseal_payload(
    sealed_token: str,
    *,
    owner_id: str,
    merchant_account_id: str,
    provider: IntegrationProvider,
    environment_mode: EnvironmentMode,
) -> dict[str, Any]:
    """Decrypt and verify AES-256-GCM ciphertext against expected tenant/provider/mode AAD."""
    if not sealed_token.startswith(_VAULT_FORMAT_PREFIX):
        raise CredentialVaultError("Unsupported sealed credential envelope format.")

    raw_b64 = sealed_token[len(_VAULT_FORMAT_PREFIX):]
    try:
        raw = base64.urlsafe_b64decode(raw_b64.encode("ascii"))
    except Exception as exc:
        raise CredentialVaultError("Corrupted credential envelope encoding.") from exc

    if len(raw) < 29:
        raise CredentialVaultError("Corrupted credential ciphertext length.")

    nonce, ciphertext = raw[:12], raw[12:]
    key = _derive_vault_aes_key()
    aad = _build_aad(
        owner_id=owner_id,
        merchant_account_id=merchant_account_id,
        provider=provider,
        environment_mode=environment_mode,
    )
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad)
    except InvalidTag as exc:
        raise CredentialVaultError(
            "Credential authentication tag verification failed."
        ) from exc

    try:
        parsed = json.loads(plaintext.decode("utf-8"))
    except Exception as exc:
        raise CredentialVaultError("Decrypted credential payload is invalid.") from exc
    if not isinstance(parsed, dict):
        raise CredentialVaultError("Decrypted credential payload must be an object.")
    return parsed


def validate_razorpay_key_pair(
    *,
    key_id: str,
    key_secret: str,
    environment_mode: EnvironmentMode,
    webhook_secret: str | None = None,
) -> tuple[str, str, str | None]:
    """Validate Razorpay key format and strict live vs. test mode isolation."""
    cleaned_id = key_id.strip()
    cleaned_secret = key_secret.strip()
    cleaned_webhook = webhook_secret.strip() if webhook_secret else None

    if not _KEY_ID_PATTERN.match(cleaned_id):
        raise CredentialVaultError(
            "Razorpay key_id must match rzp_live_<id> or rzp_test_<id>."
        )

    is_live_key = cleaned_id.startswith("rzp_live_")
    if environment_mode == EnvironmentMode.LIVE and not is_live_key:
        raise CredentialVaultError(
            "Test Razorpay credentials (rzp_test_*) cannot be configured for a LIVE merchant account."
        )
    if environment_mode == EnvironmentMode.TEST and is_live_key:
        raise CredentialVaultError(
            "Live Razorpay credentials (rzp_live_*) cannot be configured for a TEST merchant account."
        )

    if len(cleaned_secret) < 16 or len(cleaned_secret) > 128 or any(c.isspace() for c in cleaned_secret):
        raise CredentialVaultError("Razorpay key_secret format is invalid.")

    if cleaned_webhook is not None and (
        len(cleaned_webhook) < 12 or len(cleaned_webhook) > 256 or any(c.isspace() for c in cleaned_webhook)
    ):
        raise CredentialVaultError("Razorpay webhook_secret format is invalid.")

    return cleaned_id, cleaned_secret, cleaned_webhook


class CredentialVaultService:
    """Manages server-side encrypted merchant integration credentials and audit logging."""

    def __init__(self, store: PlatformStore) -> None:
        self.store = store

    def create_merchant_account(
        self,
        *,
        owner_id: str,
        display_name: str,
        environment_mode: EnvironmentMode = EnvironmentMode.LIVE,
        default_currency: str = "INR",
    ) -> MerchantAccountRecord:
        now = datetime.now(timezone.utc)
        merchant = MerchantAccountRecord(
            merchant_account_id=f"merch_{uuid4().hex[:16]}",
            owner_id=owner_id,
            display_name=display_name,
            environment_mode=environment_mode,
            status=MerchantAccountStatus.ACTIVE,
            default_currency=default_currency,
            created_at=now,
            updated_at=now,
        )
        self.store.save_merchant_account(merchant)
        self.store.append_audit_event(
            owner_id=owner_id,
            merchant_account_id=merchant.merchant_account_id,
            actor_id=owner_id,
            event_type="merchant.created",
            resource_type="merchant_account",
            resource_id=merchant.merchant_account_id,
            payload={
                "environment_mode": environment_mode.value,
                "default_currency": merchant.default_currency,
            },
        )
        return merchant

    def configure_razorpay_credentials(
        self,
        *,
        owner_id: str,
        merchant_account_id: str,
        key_id: str,
        key_secret: str,
        webhook_secret: str | None = None,
        capabilities: list[str] | None = None,
    ) -> IntegrationPublicView:
        merchant = self.store.get_merchant_account_owned(merchant_account_id, owner_id)
        if merchant is None:
            raise LookupError("Merchant account not found for owner.")
        if merchant.status != MerchantAccountStatus.ACTIVE:
            raise PermissionError("Merchant account is not active.")

        cleaned_id, cleaned_secret, cleaned_webhook = validate_razorpay_key_pair(
            key_id=key_id,
            key_secret=key_secret,
            environment_mode=merchant.environment_mode,
            webhook_secret=webhook_secret,
        )

        existing = self.store.get_integration_internal(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            provider=IntegrationProvider.RAZORPAY,
            environment_mode=merchant.environment_mode,
        )

        secret_payload: dict[str, Any] = {
            "key_id": cleaned_id,
            "key_secret": cleaned_secret,
        }
        if cleaned_webhook:
            secret_payload["webhook_secret"] = cleaned_webhook

        sealed = seal_payload(
            secret_payload,
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            provider=IntegrationProvider.RAZORPAY,
            environment_mode=merchant.environment_mode,
        )

        fingerprint = hashlib.sha256(
            f"{merchant_account_id}|{cleaned_id}|{cleaned_secret}".encode("utf-8")
        ).hexdigest()[:32]
        masked_id = mask_razorpay_key_id(cleaned_id)
        now = datetime.now(timezone.utc)

        record = IntegrationRecord(
            integration_id=existing.integration_id if existing else f"int_{uuid4().hex[:16]}",
            merchant_account_id=merchant_account_id,
            owner_id=owner_id,
            provider=IntegrationProvider.RAZORPAY,
            environment_mode=merchant.environment_mode,
            status=IntegrationStatus.ACTIVE,
            key_id_masked=masked_id,
            credential_fingerprint=fingerprint,
            encrypted_credentials=sealed,
            capabilities=list(capabilities if capabilities is not None else (existing.capabilities if existing else [])),
            last_verified_at=existing.last_verified_at if existing else None,
            last_error_code=None,
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
        self.store.save_integration(record)
        self.store.append_audit_event(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            actor_id=owner_id,
            event_type="integration.rotated" if existing else "integration.configured",
            resource_type="integration",
            resource_id=record.integration_id,
            payload={
                "provider": IntegrationProvider.RAZORPAY.value,
                "environment_mode": merchant.environment_mode.value,
                "key_id_masked": masked_id,
                "credential_fingerprint": fingerprint,
            },
        )
        return integration_to_public_view(record)

    def revoke_integration(
        self,
        *,
        owner_id: str,
        merchant_account_id: str,
        provider: IntegrationProvider,
    ) -> IntegrationPublicView:
        merchant = self.store.get_merchant_account_owned(merchant_account_id, owner_id)
        if merchant is None:
            raise LookupError("Merchant account not found for owner.")

        existing = self.store.get_integration_internal(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            provider=provider,
            environment_mode=merchant.environment_mode,
        )
        if existing is None:
            raise LookupError("Integration not found for merchant account.")

        now = datetime.now(timezone.utc)
        wiped_seal = seal_payload(
            {"revoked": True, "revoked_at": now.isoformat()},
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            provider=provider,
            environment_mode=merchant.environment_mode,
        )
        updated = existing.model_copy(
            update={
                "status": IntegrationStatus.REVOKED,
                "encrypted_credentials": wiped_seal,
                "capabilities": [],
                "updated_at": now,
            }
        )
        self.store.save_integration(updated)
        self.store.append_audit_event(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            actor_id=owner_id,
            event_type="integration.revoked",
            resource_type="integration",
            resource_id=updated.integration_id,
            payload={"provider": provider.value},
        )
        return integration_to_public_view(updated)

    def resolve_active_credentials(
        self,
        *,
        owner_id: str,
        merchant_account_id: str,
        provider: IntegrationProvider,
        required_environment_mode: EnvironmentMode | None = None,
    ) -> tuple[MerchantAccountRecord, IntegrationRecord, dict[str, Any]]:
        """
        Internal server-side resolver returning unsealed plaintext credentials in memory.
        Never serialize the returned credential dict into HTTP responses or logs.
        """
        merchant = self.store.get_merchant_account_owned(merchant_account_id, owner_id)
        if merchant is None:
            raise LookupError("Merchant account not found for owner.")
        if merchant.status != MerchantAccountStatus.ACTIVE:
            raise PermissionError("Merchant account is not active.")
        if required_environment_mode is not None and merchant.environment_mode != required_environment_mode:
            raise PermissionError(
                f"Merchant account is in {merchant.environment_mode.value} mode; "
                f"{required_environment_mode.value} mode is required."
            )

        record = self.store.get_integration_internal(
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            provider=provider,
            environment_mode=merchant.environment_mode,
        )
        if record is None:
            raise LookupError(f"No {provider.value} integration configured for merchant.")
        if record.status != IntegrationStatus.ACTIVE:
            raise PermissionError(f"Integration is not active (status: {record.status.value}).")

        plaintext = unseal_payload(
            record.encrypted_credentials,
            owner_id=owner_id,
            merchant_account_id=merchant_account_id,
            provider=provider,
            environment_mode=merchant.environment_mode,
        )
        if plaintext.get("revoked"):
            raise PermissionError("Integration credentials have been revoked.")
        return merchant, record, plaintext
