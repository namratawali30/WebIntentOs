from datetime import datetime, timezone
import os

from pydantic import BaseModel, ConfigDict, Field

from app.audit.audit_logger import AuditService
from app.storage.platform_store import PlatformStore


class ReadinessCheckItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    check_id: str
    passed: bool
    severity: str
    detail: str


class ProductionReadinessReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment: str
    ready_for_live_production: bool
    checks: list[ReadinessCheckItem] = Field(default_factory=list)
    checked_at: datetime


def evaluate_production_readiness(store: PlatformStore) -> ProductionReadinessReport:
    """
    Evaluate configuration, cryptographic, policy, and audit-chain prerequisites
    for live Razorpay production execution without reading or exposing secret values.
    """
    env = os.getenv("WEBINTENTOS_ENV", "development").strip().lower()
    is_prod = env == "production"

    secret_key = os.getenv("WEBINTENTOS_SECRET_KEY", "")
    vault_master = os.getenv("WEBINTENTOS_VAULT_MASTER_KEY", "").strip()
    debug_enabled = os.getenv("WEBINTENTOS_DEBUG", "false").strip().lower() == "true"
    docs_enabled = os.getenv(
        "WEBINTENTOS_ENABLE_DOCS",
        "false" if is_prod else "true",
    ).strip().lower() == "true"
    step_up_required = (
        os.getenv("WEBINTENTOS_REQUIRE_STEP_UP_FOR_CRITICAL", "true")
        .strip()
        .lower()
        in {"1", "true", "yes", "on"}
    )

    checks: list[ReadinessCheckItem] = []

    jwt_ok = len(secret_key) >= 32 and "replace-with" not in secret_key.lower()
    checks.append(
        ReadinessCheckItem(
            check_id="jwt_signing_key",
            passed=jwt_ok,
            severity="critical",
            detail=(
                "WEBINTENTOS_SECRET_KEY configured (>=32 chars)."
                if jwt_ok
                else "WEBINTENTOS_SECRET_KEY missing, too short, or still uses placeholder."
            ),
        )
    )

    vault_ok = (
        len(vault_master) >= 32
        and vault_master != secret_key
        and "replace-with" not in vault_master.lower()
    )
    checks.append(
        ReadinessCheckItem(
            check_id="credential_vault_master_key",
            passed=vault_ok if is_prod else True,
            severity="critical" if is_prod else "warning",
            detail=(
                "Dedicated WEBINTENTOS_VAULT_MASTER_KEY configured distinctly from JWT secret."
                if vault_ok
                else (
                    "Dedicated WEBINTENTOS_VAULT_MASTER_KEY required in production mode."
                    if is_prod
                    else "Using development fallback key derivation (set WEBINTENTOS_VAULT_MASTER_KEY before live production)."
                )
            ),
        )
    )

    checks.append(
        ReadinessCheckItem(
            check_id="debug_and_docs_hardening",
            passed=(not debug_enabled and not docs_enabled) if is_prod else (not debug_enabled),
            severity="high",
            detail=(
                "Debug mode disabled and Swagger/OpenAPI docs suppressed in production."
                if (not debug_enabled and (not is_prod or not docs_enabled))
                else "Debug mode or API docs remain enabled."
            ),
        )
    )

    checks.append(
        ReadinessCheckItem(
            check_id="step_up_verification_policy",
            passed=step_up_required,
            severity="critical",
            detail=(
                "Step-up re-authentication enforced for critical financial operations."
                if step_up_required
                else "WEBINTENTOS_REQUIRE_STEP_UP_FOR_CRITICAL is disabled."
            ),
        )
    )

    audit_res = AuditService(store=store).verify_integrity()
    checks.append(
        ReadinessCheckItem(
            check_id="audit_hash_chain_integrity",
            passed=audit_res.chain_valid,
            severity="critical",
            detail=(
                f"SHA-256 audit hash chain verified ({audit_res.events_verified} event(s))."
                if audit_res.chain_valid
                else "SHA-256 audit hash chain verification failed."
            ),
        )
    )

    all_passed = all(c.passed for c in checks)
    return ProductionReadinessReport(
        environment=env,
        ready_for_live_production=all_passed and (vault_ok if is_prod else True),
        checks=checks,
        checked_at=datetime.now(timezone.utc),
    )
