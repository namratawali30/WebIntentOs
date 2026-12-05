from contextlib import closing
from datetime import datetime, timezone
import logging
import sqlite3
from pathlib import Path

from pydantic import ValidationError

from app.schemas.workflow import WorkflowRecord

logger = logging.getLogger(__name__)


def _to_utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).isoformat()
    return value.astimezone(timezone.utc).isoformat()


class WorkflowStore:
    """Persists workflow definitions and ownership in SQLite."""

    def __init__(self, database_path: str | None = None) -> None:
        if database_path is None:
            backend_directory = Path(__file__).resolve().parents[2]
            data_directory = backend_directory / "data"
            data_directory.mkdir(parents=True, exist_ok=True)

            database_path = str(data_directory / "workflows.db")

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
                    CREATE TABLE IF NOT EXISTS workflows (
                        workflow_id TEXT PRIMARY KEY,
                        status TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        workflow_data TEXT NOT NULL,
                        owner_id TEXT
                    )
                    """
                )

                columns = {
                    row["name"]
                    for row in connection.execute(
                        "PRAGMA table_info(workflows)"
                    ).fetchall()
                }
                if "owner_id" not in columns:
                    connection.execute(
                        "ALTER TABLE workflows ADD COLUMN owner_id TEXT"
                    )

                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_workflows_owner_created
                    ON workflows(owner_id, created_at DESC)
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS
                    idx_workflows_status
                    ON workflows(status)
                    """
                )

    def save(self, workflow: WorkflowRecord) -> None:
        """Insert or update a workflow record inside a transaction."""
        payload_json = workflow.model_dump_json()
        with closing(self._get_connection()) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO workflows (
                        workflow_id,
                        status,
                        created_at,
                        updated_at,
                        workflow_data,
                        owner_id
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(workflow_id)
                    DO UPDATE SET
                        status = excluded.status,
                        updated_at = excluded.updated_at,
                        workflow_data = excluded.workflow_data,
                        owner_id = excluded.owner_id
                    """,
                    (
                        workflow.workflow_id,
                        workflow.status.value,
                        _to_utc_iso(workflow.created_at),
                        _to_utc_iso(workflow.updated_at),
                        payload_json,
                        workflow.owner_id,
                    ),
                )

    @staticmethod
    def _deserialize(raw_json: str) -> WorkflowRecord:
        try:
            return WorkflowRecord.model_validate_json(raw_json)
        except ValidationError as exc:
            logger.error("Corrupted workflow JSON encountered in SQLite.")
            raise ValueError(
                "Stored workflow record failed integrity validation."
            ) from exc

    def get_owned(
        self,
        workflow_id: str,
        owner_id: str,
    ) -> WorkflowRecord | None:
        """Retrieve a workflow only if it belongs to the specified owner."""
        if not owner_id:
            return None

        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT workflow_data
                FROM workflows
                WHERE workflow_id = ?
                  AND owner_id = ?
                  AND owner_id IS NOT NULL
                """,
                (workflow_id, owner_id),
            ).fetchone()

        if row is None:
            return None

        return self._deserialize(row["workflow_data"])

    def get_for_actor(
        self,
        workflow_id: str,
        actor_id: str,
    ) -> WorkflowRecord | None:
        """Retrieve a workflow for its owner or an explicitly authorized co-approver."""
        if not actor_id or not workflow_id:
            return None

        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT workflow_data
                FROM workflows
                WHERE workflow_id = ?
                  AND owner_id IS NOT NULL
                """,
                (workflow_id,),
            ).fetchone()

        if row is None:
            return None

        record = self._deserialize(row["workflow_data"])
        if record.owner_id == actor_id or actor_id in record.authorized_approver_ids:
            return record
        return None

    def list_by_owner(
        self,
        owner_id: str,
        limit: int = 50,
    ) -> list[WorkflowRecord]:
        """List workflows owned by the specified user, newest first."""
        if not owner_id:
            return []

        with closing(self._get_connection()) as connection:
            rows = connection.execute(
                """
                SELECT workflow_data
                FROM workflows
                WHERE owner_id = ?
                  AND owner_id IS NOT NULL
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (owner_id, limit),
            ).fetchall()

        return [self._deserialize(row["workflow_data"]) for row in rows]
