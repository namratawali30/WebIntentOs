import sqlite3
from pathlib import Path
from typing import Any


class UserStore:
    """SQLite persistence for registered WebIntentOS users."""

    def __init__(self, database_path: str | None = None) -> None:
        if database_path is None:
            backend_directory = Path(__file__).resolve().parents[2]
            data_directory = backend_directory / "data"
            data_directory.mkdir(parents=True, exist_ok=True)

            database_path = str(data_directory / "users.db")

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
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.commit()

    def create(
        self,
        user_id: str,
        email: str,
        password_hash: str,
        created_at: str,
    ) -> None:
        with self._get_connection() as connection:
            connection.execute(
                """
                INSERT INTO users (
                    user_id,
                    email,
                    password_hash,
                    created_at
                )
                VALUES (?, ?, ?, ?)
                """,
                (
                    user_id,
                    email.lower(),
                    password_hash,
                    created_at,
                ),
            )
            connection.commit()

    def get_by_email(self, email: str) -> dict[str, Any] | None:
        with self._get_connection() as connection:
            row = connection.execute(
                """
                SELECT user_id, email, password_hash, created_at
                FROM users
                WHERE email = ?
                """,
                (email.lower(),),
            ).fetchone()

        return dict(row) if row else None

    def get_by_id(self, user_id: str) -> dict[str, Any] | None:
        with self._get_connection() as connection:
            row = connection.execute(
                """
                SELECT user_id, email, password_hash, created_at
                FROM users
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()

        return dict(row) if row else None