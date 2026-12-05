from contextlib import closing
from datetime import datetime, timezone
import logging
import sqlite3
from pathlib import Path

from pydantic import ValidationError

from app.schemas.template import WorkflowTemplateRecord

logger = logging.getLogger(__name__)


def _to_utc_iso(value: datetime) -> str:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc).isoformat()
    return value.astimezone(timezone.utc).isoformat()


class TemplateStore:
    """Persists owner-scoped reusable workflow templates in SQLite."""

    def __init__(self, database_path: str | None = None) -> None:
        if database_path is None:
            backend_directory = Path(__file__).resolve().parents[2]
            data_directory = backend_directory / "data"
            data_directory.mkdir(parents=True, exist_ok=True)
            database_path = str(data_directory / "templates.db")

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
                    CREATE TABLE IF NOT EXISTS templates (
                        template_id TEXT PRIMARY KEY,
                        owner_id TEXT NOT NULL,
                        name TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        template_data TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_templates_owner_created
                    ON templates(owner_id, created_at DESC)
                    """
                )

    def save(self, template: WorkflowTemplateRecord) -> None:
        payload_json = template.model_dump_json()
        with closing(self._get_connection()) as connection:
            with connection:
                connection.execute(
                    """
                    INSERT INTO templates (
                        template_id,
                        owner_id,
                        name,
                        created_at,
                        template_data
                    )
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(template_id)
                    DO UPDATE SET
                        name = excluded.name,
                        template_data = excluded.template_data
                    """,
                    (
                        template.template_id,
                        template.owner_id,
                        template.name,
                        _to_utc_iso(template.created_at),
                        payload_json,
                    ),
                )

    @staticmethod
    def _deserialize(raw_json: str) -> WorkflowTemplateRecord:
        try:
            return WorkflowTemplateRecord.model_validate_json(raw_json)
        except ValidationError as exc:
            logger.error("Corrupted template JSON encountered in SQLite.")
            raise ValueError(
                "Stored template record failed integrity validation."
            ) from exc

    def get_owned(
        self,
        template_id: str,
        owner_id: str,
    ) -> WorkflowTemplateRecord | None:
        if not owner_id:
            return None

        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT template_data
                FROM templates
                WHERE template_id = ? AND owner_id = ?
                """,
                (template_id, owner_id),
            ).fetchone()

        if row is None:
            return None

        return self._deserialize(row["template_data"])

    def list_by_owner(
        self,
        owner_id: str,
        limit: int = 50,
    ) -> list[WorkflowTemplateRecord]:
        if not owner_id:
            return []

        with closing(self._get_connection()) as connection:
            rows = connection.execute(
                """
                SELECT template_data
                FROM templates
                WHERE owner_id = ?
                ORDER BY created_at DESC
                LIMIT ?
                """,
                (owner_id, limit),
            ).fetchall()

        return [self._deserialize(row["template_data"]) for row in rows]
