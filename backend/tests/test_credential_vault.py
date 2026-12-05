import logging
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.api import integrations as integrations_api
from app.core import auth_dependencies
from app.core.rate_limiter import auth_rate_limiter
from app.main import app
from app.schemas.governance import EnvironmentMode, IntegrationProvider
from app.security.credential_vault import (
    CredentialVaultError,
    CredentialVaultService,
    seal_payload,
    unseal_payload,
)
from app.security.redaction import REDACTED_VALUE, SensitiveDataLogFilter, redact_text, redact_value
from app.storage.platform_store import PlatformStore
from app.storage.user_store import UserStore


def test_vault_aes_gcm_aad_binding_and_production_key_requirements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("WEBINTENTOS_ENV", "development")
    monkeypatch.setenv("WEBINTENTOS_SECRET_KEY", "dev-jwt-secret-key-at-least-32-chars!!")
    monkeypatch.delenv("WEBINTENTOS_VAULT_MASTER_KEY", raising=False)

    sealed = seal_payload(
        {"key_id": "rzp_live_FakeKey123456", "key_secret": "supersecretvalue1234"},
        owner_id="owner_a",
        merchant_account_id="merch_a",
        provider=IntegrationProvider.RAZORPAY,
        environment_mode=EnvironmentMode.LIVE,
    )
    assert "supersecretvalue1234" not in sealed
    assert "FakeKey123456" not in sealed

    # Correct AAD unseals cleanly
    decrypted = unseal_payload(
        sealed,
        owner_id="owner_a",
        merchant_account_id="merch_a",
        provider=IntegrationProvider.RAZORPAY,
        environment_mode=EnvironmentMode.LIVE,
    )
    assert decrypted["key_secret"] == "supersecretvalue1234"

    # Cross-owner, cross-merchant, or cross-mode AAD replay must fail AES-GCM verification
    with pytest.raises(CredentialVaultError, match="authentication tag"):
        unseal_payload(
            sealed,
            owner_id="owner_b",
            merchant_account_id="merch_a",
            provider=IntegrationProvider.RAZORPAY,
            environment_mode=EnvironmentMode.LIVE,
        )
    with pytest.raises(CredentialVaultError, match="authentication tag"):
        unseal_payload(
            sealed,
            owner_id="owner_a",
            merchant_account_id="merch_a",
            provider=IntegrationProvider.RAZORPAY,
            environment_mode=EnvironmentMode.TEST,
        )

    # Production requires distinct WEBINTENTOS_VAULT_MASTER_KEY
    monkeypatch.setenv("WEBINTENTOS_ENV", "production")
    with pytest.raises(RuntimeError, match="WEBINTENTOS_VAULT_MASTER_KEY"):
        seal_payload(
            {"k": "v"},
            owner_id="owner_a",
            merchant_account_id="merch_a",
            provider=IntegrationProvider.RAZORPAY,
            environment_mode=EnvironmentMode.LIVE,
        )

    monkeypatch.setenv("WEBINTENTOS_VAULT_MASTER_KEY", "dev-jwt-secret-key-at-least-32-chars!!")
    with pytest.raises(RuntimeError, match="distinct"):
        seal_payload(
            {"k": "v"},
            owner_id="owner_a",
            merchant_account_id="merch_a",
            provider=IntegrationProvider.RAZORPAY,
            environment_mode=EnvironmentMode.LIVE,
        )


def test_redaction_and_log_filter() -> None:
    raw = (
        "Authorization: Basic cnpwX2xpdmVfMTIzNDpzZWNyZXQ= "
        "key=rzp_live_AbCdEfGhIj1234 key_secret=VerySecretToken999 "
        "Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig"
    )
    scrubbed = redact_text(raw)
    assert "cnpwX2xpdmVfMTIzNDpzZWNyZXQ=" not in scrubbed
    assert "AbCdEfGhIj1234" not in scrubbed
    assert "VerySecretToken999" not in scrubbed
    assert "eyJhbGciOiJIUzI1NiJ9" not in scrubbed
    assert "rzp_live_****1234" in scrubbed
    assert scrubbed.count(REDACTED_VALUE) >= 3

    nested = redact_value(
        {
            "key_id_masked": "rzp_live_****1234",
            "key_secret": "SecretPass12345678",
            "webhook_secret": "WhSec1234567890",
            "headers": {"Authorization": "Basic abcdefghijklmnop"},
        }
    )
    assert nested["key_id_masked"] == "rzp_live_****1234"
    assert nested["key_secret"] == REDACTED_VALUE
    assert nested["webhook_secret"] == REDACTED_VALUE
    assert nested["headers"]["Authorization"] == REDACTED_VALUE

    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Failed auth with key_secret=%s and %s",
        args=("MySecretValue123456", "rzp_test_MySecretTestKey99"),
        exc_info=None,
    )
    assert SensitiveDataLogFilter().filter(record) is True
    formatted = record.getMessage()
    assert "MySecretValue123456" not in formatted
    assert "MySecretTestKey99" not in formatted


def test_merchants_and_integrations_api_isolation_rotation_and_revocation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth_rate_limiter.reset()
    u_store = UserStore(database_path=str(tmp_path / "users.db"))
    p_store = PlatformStore(database_path=str(tmp_path / "platform.db"))
    v_service = CredentialVaultService(store=p_store)

    monkeypatch.setattr(auth_dependencies, "user_store", u_store)
    monkeypatch.setattr(integrations_api, "platform_store", p_store)
    monkeypatch.setattr(integrations_api, "vault_service", v_service)

    client = TestClient(app)

    # Protected route rejects unauthenticated access
    assert client.get("/api/merchants").status_code in {401, 403}

    client.post("/api/auth/register", json={"email": "owner1@example.com", "password": "StrongPassword123!"})
    client.post("/api/auth/register", json={"email": "owner2@example.com", "password": "StrongPassword123!"})
    tok1 = client.post(
        "/api/auth/login", json={"email": "owner1@example.com", "password": "StrongPassword123!"}
    ).json()["access_token"]
    tok2 = client.post(
        "/api/auth/login", json={"email": "owner2@example.com", "password": "StrongPassword123!"}
    ).json()["access_token"]

    h1 = {"Authorization": f"Bearer {tok1}"}
    h2 = {"Authorization": f"Bearer {tok2}"}

    # Create LIVE merchant
    m_resp = client.post(
        "/api/merchants",
        json={"display_name": "Acme Production", "environment_mode": "live", "default_currency": "inr"},
        headers=h1,
    )
    assert m_resp.status_code == 201
    merchant = m_resp.json()
    merchant_id = merchant["merchant_account_id"]
    assert merchant["default_currency"] == "INR"
    assert merchant["environment_mode"] == "live"

    # Test key rejected in LIVE merchant
    bad_mode = client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay",
        json={"key_id": "rzp_test_AbCdEfGh1234", "key_secret": "SecretValueAtLeast16Chars"},
        headers=h1,
    )
    assert bad_mode.status_code == 422
    assert "SecretValueAtLeast16Chars" not in bad_mode.text
    assert "AbCdEfGh1234" not in bad_mode.text

    # Configure valid LIVE credentials (synthetic format only)
    good = client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay",
        json={
            "key_id": "rzp_live_AbCdEfGh9876",
            "key_secret": "LiveSecretAtLeast16Chars",
            "webhook_secret": "WebhookSecret123456",
        },
        headers=h1,
    )
    assert good.status_code == 200
    body = good.json()
    assert body["key_id_masked"] == "rzp_live_****9876"
    assert "encrypted_credentials" not in body
    assert "LiveSecretAtLeast16Chars" not in good.text
    assert "WebhookSecret123456" not in good.text
    assert "AbCdEfGh9876" not in good.text

    # Cross-owner IDOR blocked
    assert client.get(f"/api/merchants/{merchant_id}/integrations", headers=h2).status_code == 404
    assert (
        client.post(
            f"/api/merchants/{merchant_id}/integrations/razorpay",
            json={"key_id": "rzp_live_Hijack999999", "key_secret": "HijackSecret123456"},
            headers=h2,
        ).status_code
        == 404
    )

    # Rotate credentials updates fingerprint & key mask
    rotated = client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay",
        json={
            "key_id": "rzp_live_ZzYyXxWw4321",
            "key_secret": "RotatedSecretAtLeast16",
        },
        headers=h1,
    )
    assert rotated.status_code == 200
    assert rotated.json()["key_id_masked"] == "rzp_live_****4321"
    assert rotated.json()["credential_fingerprint"] != body["credential_fingerprint"]

    # Internal unseal verifies exact rotated credentials in memory
    u1_id = u_store.get_by_email("owner1@example.com")["user_id"]
    _, _, creds = v_service.resolve_active_credentials(
        owner_id=u1_id,
        merchant_account_id=merchant_id,
        provider=IntegrationProvider.RAZORPAY,
        required_environment_mode=EnvironmentMode.LIVE,
    )
    assert creds["key_id"] == "rzp_live_ZzYyXxWw4321"
    assert creds["key_secret"] == "RotatedSecretAtLeast16"

    # Revoke wipes secret ciphertext and blocks unseal
    rev = client.post(
        f"/api/merchants/{merchant_id}/integrations/razorpay/revoke",
        headers=h1,
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "revoked"
    with pytest.raises(PermissionError, match="not active"):
        v_service.resolve_active_credentials(
            owner_id=u1_id,
            merchant_account_id=merchant_id,
            provider=IntegrationProvider.RAZORPAY,
        )
