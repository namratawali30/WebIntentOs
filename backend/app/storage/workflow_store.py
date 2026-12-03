
import json
import sqlite3

from pathlib import Path

from app.schemas.workflow import WorkflowRecord


class WorkflowStore:
    """SQLite persistence for WebIntentOS workflow records."""

    def __init__(self, database_path: str | None = None):

        if database_path is None:
            backend_directory = Path(__file__).resolve().parents[2]

            data_directory = backend_directory / "data"
            data_directory.mkdir(parents=True, exist_ok=True)

            database_path = str(
                data_directory / "workflows.db"
            )

        self.database_path = database_path

        self._initialize_database()

    def _get_connection(self) -> sqlite3.Connection:

        connection = sqlite3.connect(
            self.database_path,
            timeout=10,
        )

        connection.row_factory = sqlite3.Row

        return connection

    def _initialize_database(self) -> None:

        with self._get_connection() as connection:

            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    workflow_data TEXT NOT NULL
                )
                """
            )

            connection.commit()

    def save(self, workflow: WorkflowRecord) -> None:

        workflow_data = workflow.model_dump_json()

        with self._get_connection() as connection:

            connection.execute(
                """
                INSERT INTO workflows (
                    workflow_id,
                    status,
                    created_at,
                    updated_at,
                    workflow_data
                )
                VALUES (?, ?, ?, ?, ?)

                ON CONFLICT(workflow_id)
                DO UPDATE SET
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    workflow_data = excluded.workflow_data
                """,
                (
                    workflow.workflow_id,
                    workflow.status.value,
                    workflow.created_at.isoformat(),
                    workflow.updated_at.isoformat(),
                    workflow_data,
                ),
            )

            connection.commit()

    def get(self, workflow_id: str) -> WorkflowRecord | None:

        with self._get_connection() as connection:

            row = connection.execute(
                """
                SELECT workflow_data
                FROM workflows
                WHERE workflow_id = ?
                """,
                (workflow_id,),
            ).fetchone()

        if row is None:
            return None

        return WorkflowRecord.model_validate_json(
            row["workflow_data"]
        )

    def list_all(
        self,
        limit: int = 50,
    ) -> list[WorkflowRecord]:

        if not 1 <= limit <= 100:
            raise ValueError(
                "Limit must be between 1 and 100."
            )

        with self._get_connection() as connection:

            rows = connection.execute(
                """
                SELECT workflow_data
                FROM workflows
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()

        return [
            WorkflowRecord.model_validate_json(
                row["workflow_data"]
            )
            for row in rows
        ]
