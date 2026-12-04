import sqlite3

from pathlib import Path

from app.schemas.execution import ExecutionRecord


class ExecutionStore:
    """Persists browser execution records in SQLite."""

    def __init__(self, database_path: str | None = None):

        if database_path is None:
            backend_directory = Path(__file__).resolve().parents[2]

            data_directory = backend_directory / "data"
            data_directory.mkdir(
                parents=True,
                exist_ok=True,
            )

            database_path = str(
                data_directory / "executions.db"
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

            connection.commit()

    def save(self, record: ExecutionRecord) -> None:

        with self._get_connection() as connection:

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

                ON CONFLICT(execution_id)
                DO UPDATE SET
                    status = excluded.status,
                    record_data = excluded.record_data
                """,
                (
                    record.execution_id,
                    record.workflow_id,
                    record.status.value,
                    record.started_at.isoformat(),
                    record.model_dump_json(),
                ),
            )

            connection.commit()

    def get(
        self,
        execution_id: str,
    ) -> ExecutionRecord | None:

        with self._get_connection() as connection:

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

        return ExecutionRecord.model_validate_json(
            row["record_data"]
        )

    def list_by_workflow(
        self,
        workflow_id: str,
    ) -> list[ExecutionRecord]:

        with self._get_connection() as connection:

            rows = connection.execute(
                """
                SELECT record_data
                FROM executions
                WHERE workflow_id = ?
                ORDER BY started_at DESC
                """,
                (workflow_id,),
            ).fetchall()

        return [
            ExecutionRecord.model_validate_json(
                row["record_data"]
            )
            for row in rows
        ]