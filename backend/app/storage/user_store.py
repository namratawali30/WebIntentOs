import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any
import time


class UserStore:
    """SQLite persistence for registered WebIntentOS users and revoked tokens."""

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
                    CREATE TABLE IF NOT EXISTS users (
                        user_id TEXT PRIMARY KEY,
                        email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                        password_hash TEXT NOT NULL,
                        created_at TEXT NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS revoked_tokens (
                        jti TEXT PRIMARY KEY,
                        expires_at INTEGER NOT NULL
                    )
                    """
                )
                connection.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires
                    ON revoked_tokens(expires_at)
                    """
                )

    def create(
        self,
        user_id: str,
        email: str,
        password_hash: str,
        created_at: str,
    ) -> None:
        with closing(self._get_connection()) as connection:
            with connection:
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

    def get_by_email(self, email: str) -> dict[str, Any] | None:
        with closing(self._get_connection()) as connection:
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
        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT user_id, email, password_hash, created_at
                FROM users
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()

        return dict(row) if row else None

    def revoke_token(self, jti: str, expires_at: int) -> None:
        """Persist a revoked token ID until its expiration timestamp."""
        now_ts = int(time.time())
        with closing(self._get_connection()) as connection:
            with connection:
                connection.execute(
                    "DELETE FROM revoked_tokens WHERE expires_at <= ?",
                    (now_ts,),
                )
                connection.execute(
                    """
                    INSERT OR REPLACE INTO revoked_tokens (jti, expires_at)
                    VALUES (?, ?)
                    """,
                    (jti, expires_at),
                )

    def is_token_revoked(self, jti: str) -> bool:
        """Return True if the token ID has been explicitly revoked."""
        now_ts = int(time.time())
        with closing(self._get_connection()) as connection:
            row = connection.execute(
                """
                SELECT 1
                FROM revoked_tokens
                WHERE jti = ? AND expires_at > ?
                """,
                (jti, now_ts),
            ).fetchone()

        return row is not None
