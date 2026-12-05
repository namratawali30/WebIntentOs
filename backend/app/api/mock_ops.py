from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.sanitization import sanitize_plain_text

router = APIRouter(
    prefix="/mock-operations/api",
    tags=["Mock Operations State"],
)


class TransactionReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transaction_id: str = Field(pattern=r"^TXN\d{3,10}$")
    review_note: str = Field(min_length=3, max_length=300)

    @field_validator("review_note")
    @classmethod
    def sanitize_note(cls, value: str) -> str:
        cleaned = sanitize_plain_text(value, allow_newlines=False)
        if len(cleaned) < 3:
            raise ValueError("Review note must be at least 3 characters.")
        return cleaned


class MockOpsReviewStore:
    def __init__(self, database_path: str | None = None) -> None:
        if database_path is None:
            backend_dir = Path(__file__).resolve().parents[2]
            data_dir = backend_dir / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            database_path = str(data_dir / "mock_ops_reviews.db")

        self.database_path = database_path
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.database_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 10000")
        return conn

    def _init_db(self) -> None:
        with closing(self._get_connection()) as conn:
            with conn:
                conn.execute("PRAGMA journal_mode = WAL")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS transaction_reviews (
                        transaction_id TEXT PRIMARY KEY,
                        review_status TEXT NOT NULL,
                        review_note TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    )
                    """
                )

    def upsert(self, transaction_id: str, review_note: str) -> dict[str, str]:
        now_iso = datetime.now(timezone.utc).isoformat()
        with closing(self._get_connection()) as conn:
            with conn:
                conn.execute(
                    """
                    INSERT INTO transaction_reviews (
                        transaction_id,
                        review_status,
                        review_note,
                        updated_at
                    )
                    VALUES (?, 'flagged', ?, ?)
                    ON CONFLICT(transaction_id)
                    DO UPDATE SET
                        review_status = 'flagged',
                        review_note = excluded.review_note,
                        updated_at = excluded.updated_at
                    """,
                    (transaction_id, review_note, now_iso),
                )
        return {
            "transaction_id": transaction_id,
            "review_status": "flagged",
            "review_note": review_note,
            "updated_at": now_iso,
        }

    def list_all(self) -> dict[str, dict[str, str]]:
        with closing(self._get_connection()) as conn:
            rows = conn.execute(
                """
                SELECT transaction_id, review_status, review_note, updated_at
                FROM transaction_reviews
                """
            ).fetchall()
        return {
            row["transaction_id"]: dict(row)
            for row in rows
        }


review_store = MockOpsReviewStore()


@router.get("/reviews")
def list_reviews() -> dict[str, dict[str, str]]:
    return review_store.list_all()


@router.post("/reviews")
def flag_transaction_review(request: TransactionReviewRequest) -> dict[str, str]:
    known_transactions = {
        "TXN1001", "TXN1002", "TXN1003", "TXN1004",
        "TXN1005", "TXN1006", "TXN1007", "TXN1008", "TXN1009",
    }
    if request.transaction_id not in known_transactions:
        raise HTTPException(status_code=404, detail="Transaction ID not found.")
    return review_store.upsert(request.transaction_id, request.review_note)
