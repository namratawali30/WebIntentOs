from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.parameter_validator import (
    ParameterValidationError,
    WorkflowParameterValidator,
)
from app.providers.rule_based import RuleBasedIntentProvider
from app.schemas.execution import ExecutionRecord, ExecutionStatus
from app.schemas.intent import (
    IntentParameters,
    IntentParseRequest,
    IntentType,
)
from app.schemas.workflow import WorkflowRecord, WorkflowStatus
from app.storage.execution_store import ExecutionStore
from app.storage.workflow_store import WorkflowStore


class TestIntentParsing:
    def setup_method(self) -> None:
        self.provider = RuleBasedIntentProvider()

    def test_payment_failed_explicit_range(self) -> None:
        result = self.provider.parse(
            IntentParseRequest(
                prompt="Investigate all failed payments between 1 November 2026 and 15 November 2026."
            )
        )
        assert result.intent == IntentType.PAYMENT_INVESTIGATION
        assert result.parameters.status == "failed"
        assert result.parameters.date_from == date(2026, 11, 1)
        assert result.parameters.date_to == date(2026, 11, 15)
        assert [s.action for s in result.steps] == [
            "filter_transactions",
            "retrieve_failure_reasons",
        ]

    def test_payment_successful_and_pending(self) -> None:
        succ = self.provider.parse(
            IntentParseRequest(prompt="Show successful payments in November 2026.")
        )
        assert succ.intent == IntentType.PAYMENT_INVESTIGATION
        assert succ.parameters.status == "successful"
        assert succ.parameters.date_from == date(2026, 11, 1)
        assert succ.parameters.date_to == date(2026, 11, 30)

        pend = self.provider.parse(
            IntentParseRequest(prompt="Check pending transactions today.")
        )
        assert pend.intent == IntentType.PAYMENT_INVESTIGATION
        assert pend.parameters.status == "pending"
        today = RuleBasedIntentProvider._today()
        assert pend.parameters.date_from == today
        assert pend.parameters.date_to == today

    def test_yesterday_and_iso_range(self) -> None:
        yest = self.provider.parse(
            IntentParseRequest(prompt="Investigate payments from yesterday.")
        )
        expected = RuleBasedIntentProvider._today().fromordinal(
            RuleBasedIntentProvider._today().toordinal() - 1
        )
        assert yest.parameters.date_from == expected
        assert yest.parameters.date_to == expected

        iso = self.provider.parse(
            IntentParseRequest(
                prompt="Show failed payments from 2026-11-01 to 2026-11-15."
            )
        )
        assert iso.parameters.date_from == date(2026, 11, 1)
        assert iso.parameters.date_to == date(2026, 11, 15)

    def test_order_and_operational_reporting(self) -> None:
        order = self.provider.parse(
            IntentParseRequest(prompt="Show delayed orders in December 2026.")
        )
        assert order.intent == IntentType.ORDER_MANAGEMENT
        assert order.parameters.order_status == "delayed"
        assert order.parameters.date_from == date(2026, 12, 1)
        assert order.parameters.date_to == date(2026, 12, 31)

        report = self.provider.parse(
            IntentParseRequest(
                prompt="Generate an operational report for December 2026."
            )
        )
        assert report.intent == IntentType.OPERATIONAL_REPORTING
        assert report.parameters.report_type == "operational_summary"
        assert report.parameters.date_from == date(2026, 12, 1)
        assert report.parameters.date_to == date(2026, 12, 31)

    def test_unsupported_prompt(self) -> None:
        result = self.provider.parse(
            IntentParseRequest(prompt="Book a flight to Mumbai tomorrow.")
        )
        assert result.intent == IntentType.UNSUPPORTED
        assert result.steps == []

    @pytest.mark.parametrize(
        "prompt",
        [
            "Investigate failed payments from 31 February 2026 to 5 March 2026.",
            "Investigate failed payments from 2026-11-15 to 2026-11-01.",
            "Investigate failed payments from 2026-02-30 to 2026-03-02.",
            "Investigate failed payments from 2026-11-01.",
            "Show failed payments on 01/11/2026.",
            "Show orders in November.",
            "Show failed payments today and yesterday.",
        ],
    )
    def test_invalid_and_ambiguous_dates_rejected(self, prompt: str) -> None:
        with pytest.raises(ValueError):
            self.provider.parse(IntentParseRequest(prompt=prompt))


class TestIntentSchemaAndParameterValidator:
    def setup_method(self) -> None:
        self.validator = WorkflowParameterValidator()

    def test_intent_parameters_strict_dates(self) -> None:
        params = IntentParameters(
            status="failed",
            date_from="2026-11-01",
            date_to="2026-11-15",
        )
        assert params.date_from == date(2026, 11, 1)
        assert params.date_to == date(2026, 11, 15)

        for bad in (
            {"date_from": "2026-11-01"},
            {"date_from": "2026-02-30", "date_to": "2026-03-01"},
            {"date_from": "01-11-2026", "date_to": "15-11-2026"},
            {"date_from": "2026-11-15", "date_to": "2026-11-01"},
            {"date_from": datetime.now(), "date_to": datetime.now()},
            {"unknown_field": "x"},
        ):
            with pytest.raises(ValidationError):
                IntentParameters.model_validate(bad)

    @pytest.mark.parametrize("status", ["all", "failed", "successful", "pending"])
    def test_valid_payment_statuses(self, status: str) -> None:
        validated = self.validator.validate(
            IntentType.PAYMENT_INVESTIGATION,
            {"status": status, "date_from": "2026-11-01", "date_to": "2026-11-15"},
        )
        assert validated.status == status

    @pytest.mark.parametrize(
        "status",
        ["all", "pending", "processing", "shipped", "delivered", "delayed", "completed", "cancelled"],
    )
    def test_valid_order_statuses(self, status: str) -> None:
        validated = self.validator.validate(
            IntentType.ORDER_MANAGEMENT,
            {"order_status": status},
        )
        assert validated.order_status == status

    def test_invalid_and_conflicting_parameters(self) -> None:
        with pytest.raises(ParameterValidationError):
            self.validator.validate(
                IntentType.PAYMENT_INVESTIGATION,
                {"status": "refunded"},
            )

        with pytest.raises(ParameterValidationError):
            self.validator.validate(
                IntentType.PAYMENT_INVESTIGATION,
                {"status": "failed", "payment_status": "successful"},
            )

        with pytest.raises(ParameterValidationError):
            self.validator.validate(
                IntentType.PAYMENT_INVESTIGATION,
                {"order_status": "pending"},
            )

        with pytest.raises(ParameterValidationError):
            self.validator.validate(
                IntentType.ORDER_MANAGEMENT,
                {"order_status": "unknown_status"},
            )

        with pytest.raises(ParameterValidationError):
            self.validator.validate(
                IntentType.OPERATIONAL_REPORTING,
                {"status": "failed"},
            )

        with pytest.raises(ParameterValidationError):
            self.validator.validate(
                IntentType.OPERATIONAL_REPORTING,
                {"report_type": "financial_transfer"},
            )

    def test_legacy_stored_workflow_and_normalization(self) -> None:
        legacy = self.validator.validate(
            IntentType.PAYMENT_INVESTIGATION,
            {"status": "failed", "month": 11},
        )
        assert legacy.month == 11

        normalized = self.validator.normalize_parameters(
            IntentType.PAYMENT_INVESTIGATION,
            {"status": "failed", "date_from": "2026-11-01", "date_to": "2026-11-15"},
        )
        assert normalized["date_from"] == "2026-11-01"
        assert normalized["date_to"] == "2026-11-15"


class TestStorageOwnershipAndAtomicReservation:
    def test_workflow_store_owner_isolation_and_legacy(self, tmp_path) -> None:
        store = WorkflowStore(database_path=str(tmp_path / "workflows.db"))
        now = datetime.now(timezone.utc)

        wf_a = WorkflowRecord(
            workflow_id="wf-a",
            owner_id="user-a",
            intent=IntentType.PAYMENT_INVESTIGATION,
            description="Test A",
            parameters=IntentParameters(status="failed"),
            steps=[],
            confidence=0.95,
            status=WorkflowStatus.PENDING_APPROVAL,
            approval_message="Approve",
            created_at=now,
            updated_at=now,
        )
        wf_legacy = WorkflowRecord(
            workflow_id="wf-legacy",
            owner_id=None,
            intent=IntentType.PAYMENT_INVESTIGATION,
            description="Legacy",
            parameters=IntentParameters(status="failed"),
            steps=[],
            confidence=0.95,
            status=WorkflowStatus.PENDING_APPROVAL,
            approval_message="Approve",
            created_at=now,
            updated_at=now,
        )
        store.save(wf_a)
        store.save(wf_legacy)

        assert store.get_owned("wf-a", "user-a") is not None
        assert store.get_owned("wf-a", "user-b") is None
        assert store.get_owned("wf-legacy", "user-a") is None
        assert store.get_owned("wf-legacy", "") is None
        assert [w.workflow_id for w in store.list_by_owner("user-a")] == ["wf-a"]
        assert store.list_by_owner("user-b") == []

    def test_execution_store_atomic_reservation(self, tmp_path) -> None:
        store = ExecutionStore(database_path=str(tmp_path / "executions.db"))
        now = datetime.now(timezone.utc)

        rec1 = ExecutionRecord(
            execution_id=str(uuid4()),
            workflow_id="wf-1",
            status=ExecutionStatus.RUNNING,
            started_at=now,
        )
        rec2 = ExecutionRecord(
            execution_id=str(uuid4()),
            workflow_id="wf-1",
            status=ExecutionStatus.RUNNING,
            started_at=now,
        )

        store.reserve(rec1)
        with pytest.raises(ValueError):
            store.reserve(rec2)

        rec1.status = ExecutionStatus.COMPLETED
        rec1.finished_at = datetime.now(timezone.utc)
        store.save(rec1)

        unreserved = ExecutionRecord(
            execution_id=str(uuid4()),
            workflow_id="wf-2",
            status=ExecutionStatus.RUNNING,
            started_at=now,
        )
        with pytest.raises(LookupError):
            store.save(unreserved)


def test_intents_parse_endpoint_status_codes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient
    from app.core import auth_dependencies
    from app.core.rate_limiter import auth_rate_limiter
    from app.main import app
    from app.storage.user_store import UserStore

    auth_rate_limiter.reset()
    monkeypatch.setattr(
        auth_dependencies,
        "user_store",
        UserStore(database_path=str(tmp_path / "users.db")),
    )

    client = TestClient(app)
    assert (
        client.post(
            "/api/intents/parse",
            json={"prompt": "Investigate failed payments from 2026-11-01 to 2026-11-15."},
        ).status_code
        == 401
    )

    client.post(
        "/api/auth/register",
        json={"email": "intent@example.com", "password": "StrongPassword123!"},
    )
    tok = client.post(
        "/api/auth/login",
        json={"email": "intent@example.com", "password": "StrongPassword123!"},
    ).json()["access_token"]
    headers = {"Authorization": f"Bearer {tok}"}

    ok = client.post(
        "/api/intents/parse",
        json={"prompt": "Investigate failed payments from 2026-11-01 to 2026-11-15."},
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.json()["intent"] == "payment_investigation"
    assert ok.json()["parameters"]["date_from"] == "2026-11-01"
    assert ok.json()["parameters"]["date_to"] == "2026-11-15"

    bad = client.post(
        "/api/intents/parse",
        json={"prompt": "Investigate failed payments from 31 February 2026 to 5 March 2026."},
        headers=headers,
    )
    assert bad.status_code == 422
