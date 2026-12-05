from contextlib import closing
from datetime import datetime, timezone
import logging
import sqlite3
from pathlib import Path

from pydantic import ValidationError

from app.schemas.execution import ExecutionRecord

logger = logging.getLogger(__name__)


def _to_utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).isoformat()
    return value.astimezone(timezone.utc).isoformat()


class ExecutionStore:
    """Persists browser executions in SQLite with atomic duplicate protection."""

    def __init__(self, database_path: str | None = None) -> None:
        if database_path is None:
            backend_directory = Path(__file__).resolve().parents[2]
            data_directory = backend_directory / "data"
            data_directory.mkdir(parents=True, exist_ok=True)

            database_path = str(data_directory / "executions.db")

        self.database_path = database_path
        self._initialize_database()

    def _get_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            self.database_path,
            timeout=30,
        )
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
                    CREATE TABLE IF NOT EXISTS executions (
                        execution_id TEXT PRIMARY KEY,
                        workflow_id TEXT NOT NULL,
                        status TEXT NOT NULL,
                        started_at TEXT NOT NULL,
                        record_data TEXT NOT NULL
                    )
                    """
                )

                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_executions_workflow_id
                    ON executions(workflow_id)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_executions_started_at
                    ON executions(started_at DESC)
                    """
                )

                has_duplicates = connection.execute(
                    """
                    SELECT 1
                    FROM executions
                    GROUP BY workflow_id
                    HAVING COUNT(*) > 1
                    LIMIT 1
                    """
                ).fetchone()
                if has_duplicates is None:
                    connection.execute(
                        """
                        CREATE UNIQUE INDEX IF NOT EXISTS
                        idx_executions_workflow_unique
                        ON executions(workflow_id)
                        """
                    )

    def reserve(self, record: ExecutionRecord) -> None:
        """
        Atomically reserve a workflow for its first execution.

        Only one execution record is permitted per workflow.
        Existing running, completed, or failed records all block
        another attempt.
        """
        connection = self._get_connection()

        try:
            connection.execute("BEGIN IMMEDIATE")

            existing = connection.execute(
                """
                SELECT execution_id, status
                FROM executions
                WHERE workflow_id = ?
                LIMIT 1
                """,
                (record.workflow_id,),
            ).fetchone()

            if existing is not None:
                raise ValueError(
                    "This workflow already has an execution record. "
                    f"Current execution status: {existing['status']}. "
                    "Duplicate execution and automatic retries are blocked."
                )

            connection.execute(
                """
                INSERT INTO executions (
                    execution_id,
                    workflow_id,
                    status,
                    started_at,
                    record_data
                )
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    record.execution_id,
                    record.workflow_id,
                    record.status.value,
                    _to_utc_iso(record.started_at),
                    record.model_dump_json(),
                ),
            )

            connection.commit()

        except sqlite3.IntegrityError as exc:
            connection.rollback()
            raise ValueError(
                "This workflow already has an execution record. "
                "Duplicate execution and automatic retries are blocked."
            ) from exc

        except Exception:
            connection.rollback()
            raise

        finally:
            connection.close()

    def save(self, record: ExecutionRecord) -> None:
        """Update an already reserved execution record."""
        payload_json = record.model_dump_json()
        with closing(self._get_connection()) as connection:
            with connection:
                cursor = connection.execute(
                    """
                    UPDATE executions
                    SET status = ?,
                        record_data = ?
                    WHERE execution_id = ?
                    """,
                    (
                        record.status.value,
                        payload_json,
                        record.execution_id,
                    ),
                )

                if cursor.rowcount != 1:
                    raise LookupError(
                        "Execution record was not reserved before saving."
                    )

    @staticmethod
    def _deserialize(raw_json: str) -> ExecutionRecord:
        try:
            return ExecutionRecord.model_validate_json(raw_json)
        except ValidationError as exc:
            logger.error("Corrupted execution JSON encountered in SQLite.")
            raise ValueError(
                "Stored execution record failed integrity validation."
            ) from exc

    def get(
        self,
        execution_id: str,
    ) -> ExecutionRecord | None:
        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT record_data
                FROM executions
                WHERE execution_id = ?
                """,
                (execution_id,),
            ).fetchone()

        if row is None:
            return None

        return self._deserialize(row["record_data"])

    def list_by_workflow(
        self,
        workflow_id: str,
    ) -> list[ExecutionRecord]:
        with closing(self._get_connection()) as connection:
            rows = connection.execute(
                """
                SELECT record_data
                FROM executions
                WHERE workflow_id = ?
                ORDER BY started_at DESC
                """,
                (workflow_id,),
            ).fetchall()

        return [self._deserialize(row["record_data"]) for row in rows]
