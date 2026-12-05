from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import logging
import sqlite3
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from app.schemas.governance import (
    ApprovalDecisionStatus,
    ApprovalRecord,
    AuditEventRecord,
    EnvironmentMode,
    IdempotencyRecord,
    IdempotencyStatus,
    IntegrationProvider,
    IntegrationPublicView,
    IntegrationRecord,
    MerchantAccountRecord,
    ReconciliationRecord,
    ReconciliationStatus,
    WebhookEventRecord,
    WebhookProcessingStatus,
)

logger = logging.getLogger(__name__)

GENESIS_AUDIT_HASH = "0" * 64


def _to_utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).isoformat()
    return value.astimezone(timezone.utc).isoformat()


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def compute_audit_event_hash(
    *,
    prev_hash: str,
    event_id: str,
    owner_id: str,
    merchant_account_id: str | None,
    actor_id: str,
    event_type: str,
    resource_type: str,
    resource_id: str,
    payload: dict[str, Any],
    created_at_iso: str,
) -> str:
    """Compute SHA-256 link hash binding event metadata to previous audit chain hash."""
    body = {
        "prev_hash": prev_hash,
        "event_id": event_id,
        "owner_id": owner_id,
        "merchant_account_id": merchant_account_id,
        "actor_id": actor_id,
        "event_type": event_type,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "payload": payload,
        "created_at": created_at_iso,
    }
    return hashlib.sha256(_canonical_json(body).encode("utf-8")).hexdigest()


def integration_to_public_view(record: IntegrationRecord) -> IntegrationPublicView:
    """Project an internal IntegrationRecord to a credential-free public API model."""
    return IntegrationPublicView(
        integration_id=record.integration_id,
        merchant_account_id=record.merchant_account_id,
        owner_id=record.owner_id,
        provider=record.provider,
        environment_mode=record.environment_mode,
        status=record.status,
        key_id_masked=record.key_id_masked,
        credential_fingerprint=record.credential_fingerprint,
        capabilities=list(record.capabilities),
        last_verified_at=record.last_verified_at,
        last_error_code=record.last_error_code,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


class PlatformStore:
    """
    Transactional SQLite store for multi-merchant isolation, sealed credentials,
    immutable approvals, idempotency locks, reconciliation records, webhooks,
    and hash-chained audit events.
    """

    def __init__(self, database_path: str | None = None) -> None:
        if database_path is None:
            backend_directory = Path(__file__).resolve().parents[2]
            data_directory = backend_directory / "data"
            data_directory.mkdir(parents=True, exist_ok=True)
            database_path = str(data_directory / "platform.db")

        self.database_path = database_path
        self._initialize_database()

    def _get_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize_database(self) -> None:
        with closing(self._get_connection()) as connection:
            with connection:
                connection.execute("PRAGMA journal_mode = WAL")
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS merchant_accounts (
                        merchant_account_id TEXT PRIMARY KEY,
                        owner_id TEXT NOT NULL,
                        display_name TEXT NOT NULL,
                        environment_mode TEXT NOT NULL,
                        status TEXT NOT NULL,
                        default_currency TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        record_data TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_merchant_owner_mode
                    ON merchant_accounts(owner_id, environment_mode)
                    """
                )

                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS integrations (
                        integration_id TEXT PRIMARY KEY,
                        merchant_account_id TEXT NOT NULL
                            REFERENCES merchant_accounts(merchant_account_id) ON DELETE CASCADE,
                        owner_id TEXT NOT NULL,
                        provider TEXT NOT NULL,
                        environment_mode TEXT NOT NULL,
                        status TEXT NOT NULL,
                        credential_fingerprint TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        record_data TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_integrations_merchant_provider_mode
                    ON integrations(merchant_account_id, provider, environment_mode)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_integrations_owner
                    ON integrations(owner_id)
                    """
                )

                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS approvals (
                        approval_id TEXT PRIMARY KEY,
                        workflow_id TEXT NOT NULL,
                        owner_id TEXT NOT NULL,
                        merchant_account_id TEXT,
                        approver_id TEXT NOT NULL,
                        decision TEXT NOT NULL,
                        payload_hash TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        consumed_at TEXT,
                        execution_id TEXT,
                        record_data TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_approvals_workflow_owner
                    ON approvals(workflow_id, owner_id, created_at DESC)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_approvals_payload_hash
                    ON approvals(payload_hash)
                    """
                )

                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS idempotency_records (
                        idempotency_key TEXT PRIMARY KEY,
                        owner_id TEXT NOT NULL,
                        merchant_account_id TEXT,
                        workflow_id TEXT NOT NULL,
                        execution_id TEXT NOT NULL,
                        action_id TEXT NOT NULL,
                        payload_hash TEXT NOT NULL,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        record_data TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS idx_idempotency_exec_action
                    ON idempotency_records(execution_id, action_id)
                    """
                )

                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS reconciliation_records (
                        reconciliation_id TEXT PRIMARY KEY,
                        execution_id TEXT NOT NULL,
                        workflow_id TEXT NOT NULL,
                        owner_id TEXT NOT NULL,
                        merchant_account_id TEXT,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        resolved_at TEXT,
                        record_data TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_recon_owner_status
                    ON reconciliation_records(owner_id, status, created_at DESC)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_recon_exec
                    ON reconciliation_records(execution_id)
                    """
                )

                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS webhook_events (
                        event_id TEXT PRIMARY KEY,
                        provider TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        merchant_account_id TEXT,
                        payload_sha256 TEXT NOT NULL,
                        status TEXT NOT NULL,
                        received_at TEXT NOT NULL,
                        processed_at TEXT,
                        record_data TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_webhook_provider_status
                    ON webhook_events(provider, status, received_at DESC)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_webhook_payload_sha
                    ON webhook_events(payload_sha256)
                    """
                )

                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS audit_events (
                        sequence_no INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_id TEXT NOT NULL UNIQUE,
                        owner_id TEXT NOT NULL,
                        merchant_account_id TEXT,
                        actor_id TEXT NOT NULL,
                        event_type TEXT NOT NULL,
                        resource_type TEXT NOT NULL,
                        resource_id TEXT NOT NULL,
                        prev_hash TEXT NOT NULL,
                        event_hash TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        record_data TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_audit_owner_created
                    ON audit_events(owner_id, created_at DESC)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_audit_resource
                    ON audit_events(resource_type, resource_id)
                    """
                )

    @staticmethod
    def _deserialize(model_cls: type[Any], raw_json: str, label: str) -> Any:
        try:
            return model_cls.model_validate_json(raw_json)
        except ValidationError as exc:
            logger.error("Corrupted %s JSON encountered in platform SQLite.", label)
            raise ValueError(f"Stored {label} record failed integrity validation.") from exc

    # ------------------------------------------------------------------
    # Merchant Accounts
    # ------------------------------------------------------------------

    def save_merchant_account(self, merchant: MerchantAccountRecord) -> None:
        connection = self._get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT owner_id FROM merchant_accounts WHERE merchant_account_id = ?",
                (merchant.merchant_account_id,),
            ).fetchone()
            if existing is not None and existing["owner_id"] != merchant.owner_id:
                raise PermissionError(
                    "Merchant account ID belongs to a different owner."
                )

            connection.execute(
                """
                INSERT INTO merchant_accounts (
                    merchant_account_id, owner_id, display_name, environment_mode,
                    status, default_currency, created_at, updated_at, record_data
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(merchant_account_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    environment_mode = excluded.environment_mode,
                    status = excluded.status,
                    default_currency = excluded.default_currency,
                    updated_at = excluded.updated_at,
                    record_data = excluded.record_data
                """,
                (
                    merchant.merchant_account_id,
                    merchant.owner_id,
                    merchant.display_name,
                    merchant.environment_mode.value,
                    merchant.status.value,
                    merchant.default_currency,
                    _to_utc_iso(merchant.created_at),
                    _to_utc_iso(merchant.updated_at),
                    merchant.model_dump_json(),
                ),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get_merchant_account_owned(
        self,
        merchant_account_id: str,
        owner_id: str,
    ) -> MerchantAccountRecord | None:
        if not owner_id or not merchant_account_id:
            return None
        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT record_data FROM merchant_accounts
                WHERE merchant_account_id = ? AND owner_id = ?
                """,
                (merchant_account_id, owner_id),
            ).fetchone()
        if row is None:
            return None
        return self._deserialize(MerchantAccountRecord, row["record_data"], "merchant_account")

    def list_merchant_accounts_by_owner(self, owner_id: str) -> list[MerchantAccountRecord]:
        if not owner_id:
            return []
        with closing(self._get_connection()) as connection:
            rows = connection.execute(
                """
                SELECT record_data FROM merchant_accounts
                WHERE owner_id = ?
                ORDER BY created_at DESC
                """,
                (owner_id,),
            ).fetchall()
        return [
            self._deserialize(MerchantAccountRecord, row["record_data"], "merchant_account")
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Integrations (merchant-scoped, strict environment_mode match)
    # ------------------------------------------------------------------

    def save_integration(self, integration: IntegrationRecord) -> None:
        connection = self._get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            merchant_row = connection.execute(
                """
                SELECT owner_id, environment_mode
                FROM merchant_accounts
                WHERE merchant_account_id = ?
                """,
                (integration.merchant_account_id,),
            ).fetchone()
            if merchant_row is None or merchant_row["owner_id"] != integration.owner_id:
                raise PermissionError("Merchant account not found or does not belong to owner.")
            if merchant_row["environment_mode"] != integration.environment_mode.value:
                raise ValueError(
                    "Integration environment_mode must match merchant account environment_mode."
                )

            connection.execute(
                """
                INSERT INTO integrations (
                    integration_id, merchant_account_id, owner_id, provider,
                    environment_mode, status, credential_fingerprint,
                    created_at, updated_at, record_data
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(merchant_account_id, provider, environment_mode) DO UPDATE SET
                    integration_id = excluded.integration_id,
                    status = excluded.status,
                    credential_fingerprint = excluded.credential_fingerprint,
                    updated_at = excluded.updated_at,
                    record_data = excluded.record_data
                WHERE integrations.owner_id = excluded.owner_id
                """,
                (
                    integration.integration_id,
                    integration.merchant_account_id,
                    integration.owner_id,
                    integration.provider.value,
                    integration.environment_mode.value,
                    integration.status.value,
                    integration.credential_fingerprint,
                    _to_utc_iso(integration.created_at),
                    _to_utc_iso(integration.updated_at),
                    integration.model_dump_json(),
                ),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get_integration_internal(
        self,
        *,
        owner_id: str,
        merchant_account_id: str,
        provider: IntegrationProvider,
        environment_mode: EnvironmentMode,
    ) -> IntegrationRecord | None:
        """Internal credential lookup scoped strictly by owner, merchant, provider, and mode."""
        if not owner_id or not merchant_account_id:
            return None
        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT record_data FROM integrations
                WHERE owner_id = ?
                  AND merchant_account_id = ?
                  AND provider = ?
                  AND environment_mode = ?
                LIMIT 1
                """,
                (owner_id, merchant_account_id, provider.value, environment_mode.value),
            ).fetchone()
        if row is None:
            return None
        return self._deserialize(IntegrationRecord, row["record_data"], "integration")

    def list_integrations_public(
        self,
        owner_id: str,
        merchant_account_id: str | None = None,
    ) -> list[IntegrationPublicView]:
        if not owner_id:
            return []
        with closing(self._get_connection()) as connection:
            if merchant_account_id:
                rows = connection.execute(
                    """
                    SELECT record_data FROM integrations
                    WHERE owner_id = ? AND merchant_account_id = ?
                    ORDER BY created_at DESC
                    """,
                    (owner_id, merchant_account_id),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT record_data FROM integrations
                    WHERE owner_id = ?
                    ORDER BY created_at DESC
                    """,
                    (owner_id,),
                ).fetchall()
        records = [
            self._deserialize(IntegrationRecord, row["record_data"], "integration")
            for row in rows
        ]
        return [integration_to_public_view(r) for r in records]

    # ------------------------------------------------------------------
    # Payload-Bound Approvals
    # ------------------------------------------------------------------

    def save_approval(self, approval: ApprovalRecord) -> None:
        with closing(self._get_connection()) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO approvals (
                        approval_id, workflow_id, owner_id, merchant_account_id,
                        approver_id, decision, payload_hash, expires_at,
                        created_at, consumed_at, execution_id, record_data
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(approval_id) DO UPDATE SET
                        decision = excluded.decision,
                        consumed_at = excluded.consumed_at,
                        execution_id = excluded.execution_id,
                        record_data = excluded.record_data
                    """,
                    (
                        approval.approval_id,
                        approval.workflow_id,
                        approval.owner_id,
                        approval.merchant_account_id,
                        approval.approver_id,
                        approval.decision.value,
                        approval.payload_hash,
                        _to_utc_iso(approval.expires_at),
                        _to_utc_iso(approval.created_at),
                        _to_utc_iso(approval.consumed_at) if approval.consumed_at else None,
                        approval.execution_id,
                        approval.model_dump_json(),
                    ),
                )

    def get_latest_approval_for_workflow(
        self,
        workflow_id: str,
        owner_id: str,
    ) -> ApprovalRecord | None:
        if not workflow_id or not owner_id:
            return None
        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT record_data FROM approvals
                WHERE workflow_id = ? AND owner_id = ?
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (workflow_id, owner_id),
            ).fetchone()
        if row is None:
            return None
        return self._deserialize(ApprovalRecord, row["record_data"], "approval")

    def consume_approval_atomically(
        self,
        *,
        approval_id: str,
        owner_id: str,
        expected_payload_hash: str,
        execution_id: str,
        now: datetime | None = None,
    ) -> ApprovalRecord:
        """Atomically verify payload hash, expiry, and unused status, marking approval consumed."""
        ts = now or datetime.now(timezone.utc)
        connection = self._get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT record_data FROM approvals
                WHERE approval_id = ? AND owner_id = ?
                LIMIT 1
                """,
                (approval_id, owner_id),
            ).fetchone()
            if row is None:
                raise LookupError("Approval record not found for owner.")

            record = self._deserialize(ApprovalRecord, row["record_data"], "approval")
            if record.decision != ApprovalDecisionStatus.APPROVED:
                raise ValueError(f"Approval is not consumable (status: {record.decision.value}).")
            if record.consumed_at is not None or record.execution_id is not None:
                raise ValueError("Approval has already been consumed.")
            if record.payload_hash != expected_payload_hash.strip().lower():
                raise ValueError("Approval payload hash mismatch; parameters changed after approval.")

            expires_utc = (
                record.expires_at.replace(tzinfo=timezone.utc)
                if record.expires_at.tzinfo is None
                else record.expires_at.astimezone(timezone.utc)
            )
            now_utc = ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)
            if now_utc > expires_utc:
                record.decision = ApprovalDecisionStatus.EXPIRED
                connection.execute(
                    """
                    UPDATE approvals SET decision = ?, record_data = ?
                    WHERE approval_id = ?
                    """,
                    (record.decision.value, record.model_dump_json(), record.approval_id),
                )
                connection.commit()
                raise PermissionError("Approval has expired; re-approval is required.")

            record.decision = ApprovalDecisionStatus.CONSUMED
            record.consumed_at = now_utc
            record.execution_id = execution_id
            connection.execute(
                """
                UPDATE approvals
                SET decision = ?, consumed_at = ?, execution_id = ?, record_data = ?
                WHERE approval_id = ? AND decision = 'approved' AND consumed_at IS NULL
                """,
                (
                    record.decision.value,
                    _to_utc_iso(now_utc),
                    execution_id,
                    record.model_dump_json(),
                    record.approval_id,
                ),
            )
            if connection.total_changes == 0:
                raise ValueError("Concurrent modification prevented consuming approval.")
            connection.commit()
            return record
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    # ------------------------------------------------------------------
    # Idempotency Locks
    # ------------------------------------------------------------------

    def reserve_idempotency(self, record: IdempotencyRecord) -> IdempotencyRecord:
        """Atomically reserve an idempotency key; block payload mismatch or duplicate execution."""
        connection = self._get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """
                SELECT record_data FROM idempotency_records
                WHERE idempotency_key = ?
                LIMIT 1
                """,
                (record.idempotency_key,),
            ).fetchone()
            if existing is not None:
                prior = self._deserialize(IdempotencyRecord, existing["record_data"], "idempotency")
                if prior.payload_hash != record.payload_hash:
                    raise ValueError("Idempotency key collision with a different payload hash.")
                raise ValueError(
                    f"Idempotency key already reserved (status: {prior.status.value})."
                )

            connection.execute(
                """
                INSERT INTO idempotency_records (
                    idempotency_key, owner_id, merchant_account_id, workflow_id,
                    execution_id, action_id, payload_hash, status,
                    created_at, updated_at, record_data
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.idempotency_key,
                    record.owner_id,
                    record.merchant_account_id,
                    record.workflow_id,
                    record.execution_id,
                    record.action_id,
                    record.payload_hash,
                    record.status.value,
                    _to_utc_iso(record.created_at),
                    _to_utc_iso(record.updated_at),
                    record.model_dump_json(),
                ),
            )
            connection.commit()
            return record
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise ValueError("Duplicate idempotency reservation blocked.") from exc
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def update_idempotency_status(
        self,
        *,
        idempotency_key: str,
        status: IdempotencyStatus,
        provider_reference_id: str | None = None,
        response_summary: dict[str, Any] | None = None,
    ) -> IdempotencyRecord:
        connection = self._get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT record_data FROM idempotency_records WHERE idempotency_key = ? LIMIT 1",
                (idempotency_key,),
            ).fetchone()
            if row is None:
                raise LookupError("Idempotency record not found.")
            rec = self._deserialize(IdempotencyRecord, row["record_data"], "idempotency")
            rec.status = status
            if provider_reference_id is not None:
                rec.provider_reference_id = provider_reference_id
            if response_summary is not None:
                rec.response_summary = response_summary
            rec.updated_at = datetime.now(timezone.utc)
            connection.execute(
                """
                UPDATE idempotency_records
                SET status = ?, updated_at = ?, record_data = ?
                WHERE idempotency_key = ?
                """,
                (rec.status.value, _to_utc_iso(rec.updated_at), rec.model_dump_json(), idempotency_key),
            )
            connection.commit()
            return rec
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def get_idempotency_owned(self, idempotency_key: str, owner_id: str) -> IdempotencyRecord | None:
        if not idempotency_key or not owner_id:
            return None
        with closing(self._get_connection()) as connection:
            row = connection.execute(
                "SELECT record_data FROM idempotency_records WHERE idempotency_key = ? AND owner_id = ?",
                (idempotency_key, owner_id),
            ).fetchone()
        if row is None:
            return None
        return self._deserialize(IdempotencyRecord, row["record_data"], "idempotency")

    # ------------------------------------------------------------------
    # Reconciliation Records
    # ------------------------------------------------------------------

    def save_reconciliation(self, record: ReconciliationRecord) -> None:
        with closing(self._get_connection()) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO reconciliation_records (
                        reconciliation_id, execution_id, workflow_id, owner_id,
                        merchant_account_id, status, created_at, resolved_at, record_data
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(reconciliation_id) DO UPDATE SET
                        status = excluded.status,
                        resolved_at = excluded.resolved_at,
                        record_data = excluded.record_data
                    """,
                    (
                        record.reconciliation_id,
                        record.execution_id,
                        record.workflow_id,
                        record.owner_id,
                        record.merchant_account_id,
                        record.status.value,
                        _to_utc_iso(record.created_at),
                        _to_utc_iso(record.resolved_at) if record.resolved_at else None,
                        record.model_dump_json(),
                    ),
                )

    def list_reconciliations_by_owner(
        self,
        owner_id: str,
        status: ReconciliationStatus | None = None,
    ) -> list[ReconciliationRecord]:
        if not owner_id:
            return []
        with closing(self._get_connection()) as connection:
            if status is not None:
                rows = connection.execute(
                    """
                    SELECT record_data FROM reconciliation_records
                    WHERE owner_id = ? AND status = ?
                    ORDER BY created_at DESC
                    """,
                    (owner_id, status.value),
                ).fetchall()
            else:
                rows = connection.execute(
                    """
                    SELECT record_data FROM reconciliation_records
                    WHERE owner_id = ?
                    ORDER BY created_at DESC
                    """,
                    (owner_id,),
                ).fetchall()
        return [
            self._deserialize(ReconciliationRecord, row["record_data"], "reconciliation")
            for row in rows
        ]

    # ------------------------------------------------------------------
    # Webhook Events (idempotent replay-safe deduplication)
    # ------------------------------------------------------------------

    def record_webhook_event_if_new(self, event: WebhookEventRecord) -> bool:
        """Insert webhook event atomically; returns False if event_id was already recorded."""
        connection = self._get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT 1 FROM webhook_events WHERE event_id = ? LIMIT 1",
                (event.event_id,),
            ).fetchone()
            if existing is not None:
                connection.commit()
                return False
            connection.execute(
                """
                INSERT INTO webhook_events (
                    event_id, provider, event_type, merchant_account_id,
                    payload_sha256, status, received_at, processed_at, record_data
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.provider.value,
                    event.event_type,
                    event.merchant_account_id,
                    event.payload_sha256,
                    event.status.value,
                    _to_utc_iso(event.received_at),
                    _to_utc_iso(event.processed_at) if event.processed_at else None,
                    event.model_dump_json(),
                ),
            )
            connection.commit()
            return True
        except sqlite3.IntegrityError:
            connection.rollback()
            return False
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def update_webhook_status(
        self,
        *,
        event_id: str,
        status: WebhookProcessingStatus,
        error_message: str | None = None,
    ) -> None:
        connection = self._get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT record_data FROM webhook_events WHERE event_id = ? LIMIT 1",
                (event_id,),
            ).fetchone()
            if row is None:
                raise LookupError("Webhook event not found.")
            rec = self._deserialize(WebhookEventRecord, row["record_data"], "webhook_event")
            rec.status = status
            rec.error_message = error_message
            rec.processed_at = datetime.now(timezone.utc)
            connection.execute(
                """
                UPDATE webhook_events
                SET status = ?, processed_at = ?, record_data = ?
                WHERE event_id = ?
                """,
                (
                    rec.status.value,
                    _to_utc_iso(rec.processed_at),
                    rec.model_dump_json(),
                    event_id,
                ),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    # ------------------------------------------------------------------
    # Append-Only Hash-Chained Audit Log
    # ------------------------------------------------------------------

    def append_audit_event(
        self,
        *,
        owner_id: str,
        actor_id: str,
        event_type: str,
        resource_type: str,
        resource_id: str,
        payload: dict[str, Any] | None = None,
        merchant_account_id: str | None = None,
        event_id: str | None = None,
        created_at: datetime | None = None,
    ) -> AuditEventRecord:
        """Append an immutable hash-chained audit event inside BEGIN IMMEDIATE."""
        now_utc = created_at or datetime.now(timezone.utc)
        now_iso = _to_utc_iso(now_utc)
        resolved_event_id = event_id or f"evt_{uuid4().hex}"
        safe_payload = dict(payload or {})

        connection = self._get_connection()
        try:
            connection.execute("BEGIN IMMEDIATE")
            prev_row = connection.execute(
                """
                SELECT sequence_no, event_hash
                FROM audit_events
                ORDER BY sequence_no DESC
                LIMIT 1
                """
            ).fetchone()
            prev_hash = prev_row["event_hash"] if prev_row is not None else GENESIS_AUDIT_HASH
            next_seq = (int(prev_row["sequence_no"]) + 1) if prev_row is not None else 1

            event_hash = compute_audit_event_hash(
                prev_hash=prev_hash,
                event_id=resolved_event_id,
                owner_id=owner_id,
                merchant_account_id=merchant_account_id,
                actor_id=actor_id,
                event_type=event_type,
                resource_type=resource_type,
                resource_id=resource_id,
                payload=safe_payload,
                created_at_iso=now_iso,
            )

            record = AuditEventRecord(
                event_id=resolved_event_id,
                sequence_no=next_seq,
                owner_id=owner_id,
                merchant_account_id=merchant_account_id,
                actor_id=actor_id,
                event_type=event_type,
                resource_type=resource_type,
                resource_id=resource_id,
                payload=safe_payload,
                prev_hash=prev_hash,
                event_hash=event_hash,
                created_at=now_utc if now_utc.tzinfo else now_utc.replace(tzinfo=timezone.utc),
            )

            connection.execute(
                """
                INSERT INTO audit_events (
                    sequence_no, event_id, owner_id, merchant_account_id, actor_id,
                    event_type, resource_type, resource_id, prev_hash, event_hash,
                    created_at, record_data
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    next_seq,
                    record.event_id,
                    record.owner_id,
                    record.merchant_account_id,
                    record.actor_id,
                    record.event_type,
                    record.resource_type,
                    record.resource_id,
                    record.prev_hash,
                    record.event_hash,
                    now_iso,
                    record.model_dump_json(),
                ),
            )
            connection.commit()
            return record
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def count_recent_audit_events(
        self,
        *,
        owner_id: str,
        event_type: str,
        since: datetime,
    ) -> int:
        if not owner_id:
            return 0
        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS total FROM audit_events
                WHERE owner_id = ? AND event_type = ? AND created_at >= ?
                """,
                (owner_id, event_type, _to_utc_iso(since)),
            ).fetchone()
        return int(row["total"]) if row is not None else 0

    def list_audit_events_by_owner(
        self,
        owner_id: str,
        limit: int = 100,
    ) -> list[AuditEventRecord]:
        if not owner_id:
            return []
        with closing(self._get_connection()) as connection:
            rows = connection.execute(
                """
                SELECT record_data FROM audit_events
                WHERE owner_id = ?
                ORDER BY sequence_no DESC
                LIMIT ?
                """,
                (owner_id, limit),
            ).fetchall()
        return [
            self._deserialize(AuditEventRecord, row["record_data"], "audit_event")
            for row in rows
        ]

    def verify_audit_chain(self) -> tuple[bool, int]:
        """Verify integrity of the entire SHA-256 audit hash chain."""
        with closing(self._get_connection()) as connection:
            rows = connection.execute(
                "SELECT sequence_no, prev_hash, event_hash, record_data FROM audit_events ORDER BY sequence_no ASC"
            ).fetchall()

        expected_prev = GENESIS_AUDIT_HASH
        count = 0
        for row in rows:
            rec = self._deserialize(AuditEventRecord, row["record_data"], "audit_event")
            if (
                row["sequence_no"] != rec.sequence_no
                or row["prev_hash"] != rec.prev_hash
                or row["event_hash"] != rec.event_hash
            ):
                return False, count
            if rec.prev_hash != expected_prev:
                return False, count
            recomputed = compute_audit_event_hash(
                prev_hash=rec.prev_hash,
                event_id=rec.event_id,
                owner_id=rec.owner_id,
                merchant_account_id=rec.merchant_account_id,
                actor_id=rec.actor_id,
                event_type=rec.event_type,
                resource_type=rec.resource_type,
                resource_id=rec.resource_id,
                payload=rec.payload,
                created_at_iso=_to_utc_iso(rec.created_at),
            )
            if rec.event_hash != recomputed:
                return False, count
            expected_prev = rec.event_hash
            count += 1
        return True, count
