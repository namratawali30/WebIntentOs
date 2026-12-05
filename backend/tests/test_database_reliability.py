import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import workflows as workflows_api
from app.core import auth_dependencies
from app.core.rate_limiter import auth_rate_limiter
from app.main import app
from app.schemas.execution import ExecutionRecord, ExecutionStatus
from app.schemas.intent import IntentParameters, IntentType, WorkflowStep
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.storage.execution_store import ExecutionStore
from app.storage.user_store import UserStore
from app.storage.workflow_store import WorkflowStore


def test_workflow_store_migration_preserves_legacy_rows_and_indexes(tmp_path: Path) -> None:
    db_path = str(tmp_path / "legacy_workflows.db")

    # Create pre-owner_id schema with a legacy row
    now = datetime.now(timezone.utc)
    legacy_wf = WorkflowRecord(
        workflow_id="legacy-1",
        owner_id=None,
        intent=IntentType.PAYMENT_INVESTIGATION,
        description="Legacy workflow",
        parameters=IntentParameters(status="failed"),
        steps=[WorkflowStep(action="filter_transactions", description="Filter", requires_approval=False)],
        confidence=0.95,
        status=WorkflowStatus.PENDING_APPROVAL,
        approval_message="Approve",
        created_at=now,
        updated_at=now,
    )
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE workflows (
            workflow_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            workflow_data TEXT NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO workflows VALUES (?, ?, ?, ?, ?)",
        ("legacy-1", "pending_approval", now.isoformat(), now.isoformat(), legacy_wf.model_dump_json()),
    )
    conn.commit()
    conn.close()

    store = WorkflowStore(database_path=db_path)

    check = sqlite3.connect(db_path)
    cols = {r[1] for r in check.execute("PRAGMA table_info(workflows)").fetchall()}
    indexes = {r[1] for r in check.execute("PRAGMA index_list(workflows)").fetchall()}
    count = check.execute("SELECT COUNT(*) FROM workflows").fetchone()[0]
    check.close()

    assert "owner_id" in cols
    assert "idx_workflows_owner_created" in indexes
    assert "idx_workflows_status" in indexes
    assert count == 1
    assert store.get_owned("legacy-1", "user-1") is None


def test_utc_normalization_indexes_and_restart_recovery(tmp_path: Path) -> None:
    users_db = str(tmp_path / "users.db")
    workflows_db = str(tmp_path / "workflows.db")
    executions_db = str(tmp_path / "executions.db")

    u_store = UserStore(database_path=users_db)
    w_store = WorkflowStore(database_path=workflows_db)
    e_store = ExecutionStore(database_path=executions_db)

    ist = timezone(timedelta(hours=5, minutes=30))
    local_dt = datetime(2026, 12, 5, 18, 0, 0, tzinfo=ist)

    u_store.create("u-1", "ops@example.com", "$argon2id$hash", local_dt.astimezone(timezone.utc).isoformat())
    u_store.revoke_token("jti-1", int(datetime.now(timezone.utc).timestamp()) + 600)

    wf = WorkflowRecord(
        workflow_id="wf-persist",
        owner_id="u-1",
        intent=IntentType.ORDER_MANAGEMENT,
        description="Orders check",
        parameters=IntentParameters(order_status="pending"),
        steps=[WorkflowStep(action="filter_orders", description="Filter", requires_approval=False)],
        confidence=0.95,
        status=WorkflowStatus.APPROVED,
        approval_message="Approved",
        created_at=local_dt,
        updated_at=local_dt,
    )
    w_store.save(wf)

    rec = ExecutionRecord(
        execution_id=str(uuid4()),
        workflow_id="wf-persist",
        status=ExecutionStatus.RUNNING,
        started_at=local_dt,
    )
    e_store.reserve(rec)
    rec.status = ExecutionStatus.COMPLETED
    rec.finished_at = datetime.now(timezone.utc)
    e_store.save(rec)

    # Verify UTC timestamps and indexes in SQLite
    w_conn = sqlite3.connect(workflows_db)
    row_ts = w_conn.execute("SELECT created_at FROM workflows WHERE workflow_id = ?", ("wf-persist",)).fetchone()[0]
    w_conn.close()
    assert row_ts.endswith("+00:00")

    e_conn = sqlite3.connect(executions_db)
    e_row_ts = e_conn.execute("SELECT started_at FROM executions WHERE workflow_id = ?", ("wf-persist",)).fetchone()[0]
    e_indexes = {r[1] for r in e_conn.execute("PRAGMA index_list(executions)").fetchall()}
    e_conn.close()
    assert e_row_ts.endswith("+00:00")
    assert "idx_executions_workflow_id" in e_indexes
    assert "idx_executions_started_at" in e_indexes
    assert "idx_executions_workflow_unique" in e_indexes

    # Simulate application restart by creating fresh store instances
    u_restarted = UserStore(database_path=users_db)
    w_restarted = WorkflowStore(database_path=workflows_db)
    e_restarted = ExecutionStore(database_path=executions_db)

    assert u_restarted.get_by_email("ops@example.com") is not None
    assert u_restarted.is_token_revoked("jti-1") is True
    assert w_restarted.get_owned("wf-persist", "u-1") is not None
    assert len(e_restarted.list_by_workflow("wf-persist")) == 1

    # Duplicate execution remains blocked after restart
    with pytest.raises(ValueError, match="already has an execution record"):
        e_restarted.reserve(
            ExecutionRecord(
                execution_id=str(uuid4()),
                workflow_id="wf-persist",
                status=ExecutionStatus.RUNNING,
                started_at=datetime.now(timezone.utc),
            )
        )


def test_corrupted_json_and_safe_sqlite_error_handling(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workflows_db = str(tmp_path / "corrupt_wf.db")
    executions_db = str(tmp_path / "corrupt_exec.db")
    w_store = WorkflowStore(database_path=workflows_db)
    e_store = ExecutionStore(database_path=executions_db)

    # Inject corrupted JSON into workflows and executions
    wc = sqlite3.connect(workflows_db)
    wc.execute(
        "INSERT INTO workflows VALUES (?, ?, ?, ?, ?, ?)",
        ("wf-bad", "approved", "2026-12-05T00:00:00+00:00", "2026-12-05T00:00:00+00:00", "{bad json", "u-1"),
    )
    wc.commit()
    wc.close()

    ec = sqlite3.connect(executions_db)
    ec.execute(
        "INSERT INTO executions VALUES (?, ?, ?, ?, ?)",
        ("ex-bad", "wf-bad", "completed", "2026-12-05T00:00:00+00:00", "{bad json"),
    )
    ec.commit()
    ec.close()

    with pytest.raises(ValueError, match="integrity validation"):
        w_store.get_owned("wf-bad", "u-1")

    with pytest.raises(ValueError, match="integrity validation"):
        e_store.get("ex-bad")

    # Verify global sqlite3.Error handler does not leak DB details
    auth_rate_limiter.reset()
    u_store = UserStore(database_path=str(tmp_path / "users.db"))
    monkeypatch.setattr(auth_dependencies, "user_store", u_store)

    client = TestClient(app, raise_server_exceptions=False)
    client.post("/api/auth/register", json={"email": "dberr@example.com", "password": "StrongPassword123!"})
    tok = client.post(
        "/api/auth/login",
        json={"email": "dberr@example.com", "password": "StrongPassword123!"},
    ).json()["access_token"]

    def raise_db_err(*args, **kwargs):
        raise sqlite3.OperationalError("no such table: secret_internal_table")

    monkeypatch.setattr(workflows_api.workflow_service, "get_history", raise_db_err)
    resp = client.get("/api/workflows/", headers={"Authorization": f"Bearer {tok}"})
    assert resp.status_code == 500
    assert resp.json() == {"detail": "A database error occurred. Please try again later."}
    assert "secret_internal_table" not in resp.text
