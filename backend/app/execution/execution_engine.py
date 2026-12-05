import asyncio
from datetime import datetime, time as dt_time, timezone
import logging
import time
from typing import Any, Callable
from uuid import uuid4

from app.automation.browser_manager import BrowserManager
from app.automation.navigation import BrowserNavigation
from app.core.exception_manager import ExceptionClassifier
from app.core.parameter_validator import ParameterValidationError, WorkflowParameterValidator
from app.core.permission_manager import PermissionManager
from app.discovery.state_inspector import LiveStateInspector
from app.execution.action_handlers import ActionHandlers, StateVerificationError
from app.execution.execution_logger import ExecutionLogger
from app.execution.idempotency_manager import IdempotencyManager
from app.execution.reconciliation_service import ReconciliationService
from app.integrations.payments.razorpay_connector import RazorpayConnector
from app.integrations.payments.razorpay_errors import RazorpayError
from app.registry.workflow_registry import WorkflowRegistry
from app.schemas.execution import (
    ActionEvidence,
    ExecutionEvidence,
    ExecutionRecord,
    ExecutionStatus,
    VerificationCheck,
    VerificationResult,
)
from app.schemas.governance import IntegrationProvider
from app.schemas.workflow import (
    WorkflowRecord,
    WorkflowStatus,
)
from app.security.approval_binder import ApprovalBinder
from app.security.credential_vault import CredentialVaultService
from app.security.redaction import redact_text
from app.storage.execution_store import ExecutionStore
from app.storage.platform_store import PlatformStore
from app.storage.workflow_store import WorkflowStore

logger = logging.getLogger(__name__)


class ExecutionEngine:
    """Executes approved workflows via controlled Playwright or verified Razorpay API actions."""

    ACTION_SELECTORS = {
        "filter_transactions": [
            "#transaction-status",
            "#transaction-customer",
            "#transaction-date-from",
            "#transaction-date-to",
            "#filter-transactions",
            "#transactions-table",
        ],
        "retrieve_failure_reasons": [
            "#transaction-status",
            "#transaction-customer",
            "#transaction-date-from",
            "#transaction-date-to",
            "#filter-transactions",
            "#transactions-table",
        ],
        "retrieve_transaction_details": [
            "#transaction-status",
            "#transaction-customer",
            "#transaction-date-from",
            "#transaction-date-to",
            "#filter-transactions",
            "#transactions-table",
        ],
        "generate_payment_report": [
            "#transaction-status",
            "#transaction-customer",
            "#transaction-date-from",
            "#transaction-date-to",
            "#filter-transactions",
            "#transactions-table",
        ],
        "flag_transaction_for_review": [
            "#review-txn-id",
            "#review-note",
            "#submit-review",
            "#transactions-table",
        ],
        "filter_orders": [
            "#order-status",
            "#order-customer",
            "#order-date-from",
            "#order-date-to",
            "#filter-orders",
            "#orders-table",
        ],
        "summarize_orders": [
            "#order-status",
            "#order-customer",
            "#order-date-from",
            "#order-date-to",
            "#filter-orders",
            "#orders-table",
        ],
        "collect_operational_metrics": [
            "#transaction-date-from",
            "#transaction-date-to",
            "#transactions-table",
            "#order-date-from",
            "#order-date-to",
            "#orders-table",
        ],
        "generate_operational_report": [
            "#transaction-date-from",
            "#transaction-date-to",
            "#transactions-table",
            "#order-date-from",
            "#order-date-to",
            "#orders-table",
        ],
    }

    CRITICAL_ACTIONS = {
        "razorpay_create_refund",
        "razorpay_capture_payment",
    }

    def __init__(
        self,
        registry: WorkflowRegistry,
        permission_manager: PermissionManager,
        browser_manager: BrowserManager,
        navigation: BrowserNavigation,
        action_handlers: ActionHandlers,
        logger: ExecutionLogger,
        store: ExecutionStore,
        *,
        platform_store: PlatformStore | None = None,
        vault_service: CredentialVaultService | None = None,
        workflow_store: WorkflowStore | None = None,
        connector_factory: Callable[..., RazorpayConnector] | None = None,
    ) -> None:
        self.registry = registry
        self.permission_manager = permission_manager
        self.browser_manager = browser_manager
        self.navigation = navigation
        self.action_handlers = action_handlers
        self.logger = logger
        self.store = store
        self.parameter_validator = WorkflowParameterValidator()
        self.platform_store = platform_store
        self.vault_service = vault_service
        self.workflow_store = workflow_store
        self._connector_factory = connector_factory or (lambda **kw: RazorpayConnector(**kw))
        self.approval_binder = ApprovalBinder(platform_store) if platform_store else None
        self.idempotency_manager = IdempotencyManager(platform_store) if platform_store else None
        self.reconciliation_service = (
            ReconciliationService(
                platform_store=platform_store,
                vault_service=vault_service,
                execution_store=store,
                workflow_store=workflow_store,
                connector_factory=self._connector_factory,
            )
            if platform_store and vault_service
            else None
        )

    @staticmethod
    def _applied_filters(normalized_parameters: dict[str, Any]) -> dict[str, Any]:
        return {
            key: value
            for key, value in normalized_parameters.items()
            if value is not None
        }

    @staticmethod
    def _extract_records_and_summary(
        action_name: str,
        result: dict[str, Any],
    ) -> tuple[int, list[dict[str, Any]], str]:
        if "records" in result and isinstance(result["records"], list):
            rows = result["records"]
            return len(rows), rows, f"Inspected {len(rows)} filtered transaction record(s)."

        if "transactions" in result and isinstance(result["transactions"], list):
            rows = result["transactions"]
            return len(rows), rows, f"Retrieved {len(rows)} transaction record(s)."

        if "failure_reasons" in result and isinstance(result["failure_reasons"], list):
            rows = result["failure_reasons"]
            return len(rows), rows, f"Extracted {len(rows)} failure reason(s)."

        if "orders" in result and isinstance(result["orders"], list):
            rows = result["orders"]
            return len(rows), rows, f"Inspected {len(rows)} filtered order record(s)."

        if action_name == "flag_transaction_for_review":
            txn = result.get("transaction_id", "")
            return 1, [], f"Flagged transaction {txn} for review and verified DOM state."

        if action_name == "generate_payment_report":
            count = int(result.get("total_transactions", 0))
            total = result.get("total_amount", 0.0)
            return count, [], f"Compiled payment report across {count} record(s) (amount: {total})."

        if action_name == "summarize_orders":
            count = int(result.get("total_orders", 0))
            total = result.get("total_amount", 0.0)
            return count, [], f"Summarized {count} order record(s) (amount: {total})."

        if action_name == "collect_operational_metrics":
            count = int(result.get("transaction_count", 0)) + int(result.get("order_count", 0))
            return count, [], (
                f"Collected {result.get('transaction_count', 0)} transaction(s) and "
                f"{result.get('order_count', 0)} order(s)."
            )

        if action_name == "generate_operational_report":
            report = result.get("report", {})
            count = int(report.get("transaction_count", 0)) + int(report.get("order_count", 0))
            return count, [], f"Generated operational report across {count} total record(s)."

        count = int(result.get("record_count", 0))
        return count, [], f"Completed action '{action_name}' ({count} record(s))."

    @staticmethod
    def _sanitize_error(exc: Exception) -> str:
        _, message = ExceptionClassifier.classify_execution_error(exc)
        return message

    def _sync_workflow_status(self, workflow: WorkflowRecord, exec_status: ExecutionStatus) -> None:
        if self.workflow_store is None or not workflow.owner_id:
            return
        mapping = {
            ExecutionStatus.COMPLETED: WorkflowStatus.COMPLETED,
            ExecutionStatus.FAILED: WorkflowStatus.FAILED,
            ExecutionStatus.REQUIRES_RECONCILIATION: WorkflowStatus.REQUIRES_RECONCILIATION,
            ExecutionStatus.CANCELLED: WorkflowStatus.CANCELLED,
            ExecutionStatus.EXPIRED: WorkflowStatus.EXPIRED,
        }
        target_wf_status = mapping.get(exec_status)
        if target_wf_status is None:
            return
        workflow.status = target_wf_status
        workflow.updated_at = datetime.now(timezone.utc)
        self.workflow_store.save(workflow)

    async def execute(
        self,
        workflow: WorkflowRecord,
    ) -> ExecutionRecord:
        if workflow.status != WorkflowStatus.APPROVED:
            raise ValueError(
                "Only approved workflows can be executed."
            )

        if self.permission_manager.is_approval_expired(workflow):
            raise ValueError(
                "Workflow approval has expired. Please create and approve a new workflow."
            )

        if not self.permission_manager.can_execute(workflow):
            raise ValueError(
                "Workflow failed permission validation."
            )

        for step in workflow.steps:
            self.registry.get_action(step.action)

        # Must run before execution record creation and reservation.
        normalized_parameters = self.parameter_validator.normalize_parameters(
            workflow.intent,
            workflow.parameters,
        )

        is_razorpay = any(step.action.startswith("razorpay_") for step in workflow.steps)
        if is_razorpay:
            return await self._execute_razorpay_workflow(
                workflow=workflow,
                normalized_parameters=normalized_parameters,
            )

        return await self._execute_browser_workflow(
            workflow=workflow,
            normalized_parameters=normalized_parameters,
        )

    async def _execute_browser_workflow(
        self,
        *,
        workflow: WorkflowRecord,
        normalized_parameters: dict[str, Any],
    ) -> ExecutionRecord:
        record = ExecutionRecord(
            execution_id=str(uuid4()),
            workflow_id=workflow.workflow_id,
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            status=ExecutionStatus.RUNNING,
            started_at=datetime.now(timezone.utc),
        )

        self.logger.add(
            record,
            "INFO",
            "execution",
            "Workflow execution started.",
        )

        # Atomic reservation prevents concurrent or repeated execution.
        self.store.reserve(record)

        exec_start = time.perf_counter()
        step_evidence: list[ActionEvidence] = []
        primary_source_records: list[dict[str, Any]] = []
        verification_checks: list[VerificationCheck] = []
        discrepancies: list[str] = []
        max_records_count = 0
        current_step = "navigation"

        try:
            async with self.browser_manager.session() as page:
                await self.navigation.open_dashboard(page)

                verification_checks.append(
                    VerificationCheck(
                        name="dashboard_navigation",
                        passed=True,
                        detail=f"Verified trusted destination {self.navigation.dashboard_url}",
                    )
                )

                self.logger.add(
                    record,
                    "INFO",
                    "browser",
                    "Mock operations dashboard opened and destination verified.",
                )
                self.store.save(record)

                for step in workflow.steps:
                    action_name = step.action
                    current_step = action_name
                    action_definition = self.registry.get_action(action_name)

                    self.logger.add(
                        record,
                        "INFO",
                        action_name,
                        f"Starting: {action_definition.description}",
                    )
                    self.store.save(record)

                    step_start = time.perf_counter()
                    result = await self.action_handlers.execute(
                        action_name=action_name,
                        page=page,
                        parameters=normalized_parameters,
                    )
                    step_ms = max(1, int((time.perf_counter() - step_start) * 1000))

                    for raw_check in result.get("verification_checks", []):
                        verification_checks.append(VerificationCheck.model_validate(raw_check))

                    record.results.append(result)
                    rec_count, rows, summary = self._extract_records_and_summary(
                        action_name,
                        result,
                    )
                    max_records_count = max(max_records_count, rec_count)
                    if rows and not primary_source_records:
                        primary_source_records = rows[:200]

                    step_evidence.append(
                        ActionEvidence(
                            action=action_name,
                            duration_ms=step_ms,
                            records_count=rec_count,
                            selectors_used=self.ACTION_SELECTORS.get(action_name, []),
                            summary=summary,
                        )
                    )

                    self.logger.add(
                        record,
                        "INFO",
                        action_name,
                        f"{summary} ({step_ms} ms)",
                    )

                    self.store.save(record)

            record.status = ExecutionStatus.COMPLETED
            record.evidence = ExecutionEvidence(
                target_url=self.navigation.dashboard_url,
                applied_filters=self._applied_filters(normalized_parameters),
                total_duration_ms=max(1, int((time.perf_counter() - exec_start) * 1000)),
                source_records_count=max_records_count,
                step_evidence=step_evidence,
                source_records=primary_source_records,
                verification=VerificationResult(
                    passed=True,
                    checks=verification_checks,
                    discrepancies=[],
                ),
            )

            self.logger.add(
                record,
                "INFO",
                "execution",
                "All workflow actions and state verifications completed successfully.",
            )

        except StateVerificationError as exc:
            logger.warning("State verification failed for workflow_id=%s step=%s", workflow.workflow_id, current_step)
            safe_message = " ".join(str(exc).split())[:300]
            discrepancies.append(safe_message)
            verification_checks.append(
                VerificationCheck(
                    name=f"{current_step}_verification",
                    passed=False,
                    detail=safe_message,
                )
            )
            record.status = ExecutionStatus.FAILED
            record.exception_type = "state_verification_failed"
            record.failed_step = current_step
            record.error_message = safe_message
            record.evidence = ExecutionEvidence(
                target_url=self.navigation.dashboard_url,
                applied_filters=self._applied_filters(normalized_parameters),
                total_duration_ms=max(1, int((time.perf_counter() - exec_start) * 1000)),
                source_records_count=max_records_count,
                step_evidence=step_evidence,
                source_records=primary_source_records,
                verification=VerificationResult(
                    passed=False,
                    checks=verification_checks,
                    discrepancies=discrepancies,
                ),
            )
            self.logger.add(
                record,
                "ERROR",
                current_step,
                f"State verification failed: {safe_message}",
            )

        except Exception as exc:
            logger.exception("Workflow execution failed for workflow_id=%s step=%s", workflow.workflow_id, current_step)
            exc_type, safe_message = ExceptionClassifier.classify_execution_error(exc)
            record.status = ExecutionStatus.FAILED
            record.exception_type = exc_type
            record.failed_step = current_step
            record.error_message = safe_message
            record.evidence = ExecutionEvidence(
                target_url=self.navigation.dashboard_url,
                applied_filters=self._applied_filters(normalized_parameters),
                total_duration_ms=max(1, int((time.perf_counter() - exec_start) * 1000)),
                source_records_count=max_records_count,
                step_evidence=step_evidence,
                source_records=primary_source_records,
                verification=VerificationResult(
                    passed=False,
                    checks=verification_checks,
                    discrepancies=[safe_message],
                ),
            )

            self.logger.add(
                record,
                "ERROR",
                current_step,
                f"Execution failed ({exc_type}): {safe_message}",
            )

        finally:
            record.finished_at = datetime.now(timezone.utc)
            self.store.save(record)
            self._sync_workflow_status(workflow, record.status)

        return record

    async def _execute_razorpay_workflow(
        self,
        *,
        workflow: WorkflowRecord,
        normalized_parameters: dict[str, Any],
    ) -> ExecutionRecord:
        if (
            not self.platform_store
            or not self.vault_service
            or not self.approval_binder
            or not self.idempotency_manager
            or not self.reconciliation_service
        ):
            raise RuntimeError("Razorpay execution dependencies are not configured on ExecutionEngine.")
        if not workflow.owner_id or not workflow.merchant_account_id:
            raise ParameterValidationError(
                "Razorpay execution requires owner_id and merchant_account_id."
            )

        has_critical = any(step.action in self.CRITICAL_ACTIONS for step in workflow.steps)
        if has_critical or workflow.approval_id:
            self.approval_binder.verify_payload_binding(workflow)

        merchant, _, creds = self.vault_service.resolve_active_credentials(
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            provider=IntegrationProvider.RAZORPAY,
        )
        connector = self._connector_factory(
            key_id=str(creds["key_id"]),
            key_secret=str(creds["key_secret"]),
            environment_mode=merchant.environment_mode,
        )

        # Pre-write live eligibility verification BEFORE execution reservation / mutation
        payment_id = workflow.parameters.payment_id
        if has_critical:
            if not payment_id:
                raise ParameterValidationError("Critical Razorpay action requires a target payment_id.")
            inspector = LiveStateInspector(
                store=self.platform_store,
                vault_service=self.vault_service,
                connector_factory=self._connector_factory,
            )
            eligibility = await asyncio.to_thread(
                inspector.inspect_payment_eligibility,
                owner_id=workflow.owner_id,
                merchant_account_id=workflow.merchant_account_id,
                payment_id=payment_id,
                requested_refund_minor=workflow.parameters.amount_minor,
            )
            if "razorpay_create_refund" in [s.action for s in workflow.steps] and not eligibility.eligible_for_refund:
                raise ParameterValidationError(
                    eligibility.disqualification_reason or "Payment is not eligible for refund."
                )
            if "razorpay_capture_payment" in [s.action for s in workflow.steps] and not eligibility.eligible_for_capture:
                raise ParameterValidationError(
                    f"Payment status '{eligibility.status}' is not eligible for capture."
                )

        record = ExecutionRecord(
            execution_id=str(uuid4()),
            workflow_id=workflow.workflow_id,
            owner_id=workflow.owner_id,
            merchant_account_id=workflow.merchant_account_id,
            status=ExecutionStatus.RUNNING,
            started_at=datetime.now(timezone.utc),
        )
        self.logger.add(record, "INFO", "execution", "Razorpay API execution started.")
        self.store.reserve(record)

        if has_critical or workflow.approval_id:
            self.approval_binder.consume_approval(
                workflow=workflow,
                execution_id=record.execution_id,
            )

        exec_start = time.perf_counter()
        step_evidence: list[ActionEvidence] = []
        primary_source_records: list[dict[str, Any]] = []
        verification_checks: list[VerificationCheck] = []
        max_records_count = 0
        current_step = "razorpay_connect"

        try:
            for step in workflow.steps:
                action_name = step.action
                current_step = action_name
                step_start = time.perf_counter()

                res_dict, rows, checks, summary = await asyncio.to_thread(
                    self._execute_single_razorpay_step,
                    connector=connector,
                    workflow=workflow,
                    execution_id=record.execution_id,
                    action_name=action_name,
                )

                step_ms = max(1, int((time.perf_counter() - step_start) * 1000))
                record.results.append(res_dict)
                verification_checks.extend(checks)
                max_records_count = max(max_records_count, len(rows) if rows else 1)
                if rows and not primary_source_records:
                    primary_source_records = rows[:200]

                step_evidence.append(
                    ActionEvidence(
                        action=action_name,
                        duration_ms=step_ms,
                        records_count=len(rows) if rows else 1,
                        selectors_used=[],
                        summary=summary,
                    )
                )
                self.logger.add(record, "INFO", action_name, f"{summary} ({step_ms} ms)")
                self.store.save(record)

            record.status = ExecutionStatus.COMPLETED
            record.evidence = ExecutionEvidence(
                target_url=connector.base_url,
                applied_filters=self._applied_filters(normalized_parameters),
                total_duration_ms=max(1, int((time.perf_counter() - exec_start) * 1000)),
                source_records_count=max_records_count,
                step_evidence=step_evidence,
                source_records=primary_source_records,
                verification=VerificationResult(
                    passed=True,
                    checks=verification_checks,
                    discrepancies=[],
                ),
            )
            self.logger.add(
                record,
                "INFO",
                "execution",
                "All Razorpay operations and post-execution verifications completed.",
            )

        except RazorpayError as exc:
            safe_message = redact_text(str(exc))[:300]
            if exc.uncertain_outcome and current_step in self.CRITICAL_ACTIONS:
                idem_key = self.idempotency_manager.build_key(workflow.workflow_id, current_step)
                self.idempotency_manager.mark_requires_reconciliation(
                    idempotency_key=idem_key,
                    reason=safe_message,
                )
                recon = self.reconciliation_service.open_reconciliation(
                    workflow=workflow,
                    execution_id=record.execution_id,
                    action_id=current_step,
                    resource_id=workflow.parameters.payment_id,
                    idempotency_key=idem_key,
                    reason=safe_message,
                )
                record.status = ExecutionStatus.REQUIRES_RECONCILIATION
                record.exception_type = "uncertain_provider_outcome"
                record.failed_step = current_step
                record.error_message = (
                    f"{safe_message} (Reconciliation {recon.reconciliation_id} opened; automatic retry blocked.)"
                )
                verification_checks.append(
                    VerificationCheck(
                        name=f"{current_step}_reconciliation",
                        passed=False,
                        detail=f"Uncertain provider outcome queued in {recon.reconciliation_id}",
                    )
                )
            else:
                if current_step in self.CRITICAL_ACTIONS:
                    idem_key = self.idempotency_manager.build_key(workflow.workflow_id, current_step)
                    try:
                        self.idempotency_manager.mark_failed(
                            idempotency_key=idem_key,
                            reason=safe_message,
                        )
                    except LookupError:
                        pass
                record.status = ExecutionStatus.FAILED
                record.exception_type = exc.code
                record.failed_step = current_step
                record.error_message = safe_message

            record.evidence = ExecutionEvidence(
                target_url=connector.base_url,
                applied_filters=self._applied_filters(normalized_parameters),
                total_duration_ms=max(1, int((time.perf_counter() - exec_start) * 1000)),
                source_records_count=max_records_count,
                step_evidence=step_evidence,
                source_records=primary_source_records,
                verification=VerificationResult(
                    passed=False,
                    checks=verification_checks,
                    discrepancies=[safe_message],
                ),
            )
            self.logger.add(record, "ERROR", current_step, record.error_message or safe_message)

        except StateVerificationError as exc:
            safe_message = redact_text(str(exc))[:300]
            record.status = ExecutionStatus.FAILED
            record.exception_type = "state_verification_failed"
            record.failed_step = current_step
            record.error_message = safe_message
            verification_checks.append(
                VerificationCheck(name=f"{current_step}_verification", passed=False, detail=safe_message)
            )
            record.evidence = ExecutionEvidence(
                target_url=connector.base_url,
                applied_filters=self._applied_filters(normalized_parameters),
                total_duration_ms=max(1, int((time.perf_counter() - exec_start) * 1000)),
                source_records_count=max_records_count,
                step_evidence=step_evidence,
                source_records=primary_source_records,
                verification=VerificationResult(
                    passed=False,
                    checks=verification_checks,
                    discrepancies=[safe_message],
                ),
            )
            self.logger.add(record, "ERROR", current_step, f"State verification failed: {safe_message}")

        except Exception as exc:
            logger.exception("Razorpay execution error for workflow_id=%s", workflow.workflow_id)
            exc_type, safe_message = ExceptionClassifier.classify_execution_error(exc)
            safe_message = redact_text(safe_message)
            record.status = ExecutionStatus.FAILED
            record.exception_type = exc_type
            record.failed_step = current_step
            record.error_message = safe_message
            record.evidence = ExecutionEvidence(
                target_url=connector.base_url,
                applied_filters=self._applied_filters(normalized_parameters),
                total_duration_ms=max(1, int((time.perf_counter() - exec_start) * 1000)),
                source_records_count=max_records_count,
                step_evidence=step_evidence,
                source_records=primary_source_records,
                verification=VerificationResult(
                    passed=False,
                    checks=verification_checks,
                    discrepancies=[safe_message],
                ),
            )
            self.logger.add(record, "ERROR", current_step, f"Execution failed: {safe_message}")

        finally:
            record.finished_at = datetime.now(timezone.utc)
            self.store.save(record)
            self._sync_workflow_status(workflow, record.status)

        return record

    def _execute_single_razorpay_step(
        self,
        *,
        connector: RazorpayConnector,
        workflow: WorkflowRecord,
        execution_id: str,
        action_name: str,
    ) -> tuple[dict[str, Any], list[dict[str, Any]], list[VerificationCheck], str]:
        params = workflow.parameters

        if action_name == "razorpay_list_payments":
            from_ts = (
                int(datetime.combine(params.date_from, dt_time.min, tzinfo=timezone.utc).timestamp())
                if params.date_from
                else None
            )
            to_ts = (
                int(datetime.combine(params.date_to, dt_time.max, tzinfo=timezone.utc).timestamp())
                if params.date_to
                else None
            )
            payments = connector.list_payments(count=50, from_ts=from_ts, to_ts=to_ts)
            if params.payment_status or params.status:
                want = (params.payment_status or params.status or "").lower()
                if want != "all":
                    payments = [p for p in payments if p.status.lower() == want]
            rows = [p.model_dump() for p in payments]
            check = VerificationCheck(
                name="razorpay_list_payments",
                passed=True,
                detail=f"Retrieved {len(rows)} Razorpay payment(s).",
            )
            return {"payments": rows}, rows, [check], f"Listed {len(rows)} Razorpay payment(s)."

        if action_name == "razorpay_fetch_payment":
            if not params.payment_id:
                raise ParameterValidationError("payment_id is required.")
            payment = connector.get_payment(params.payment_id)
            row = payment.model_dump()
            check = VerificationCheck(
                name="razorpay_fetch_payment",
                passed=True,
                detail=f"Verified payment {payment.id} status={payment.status}, captured={payment.captured}.",
            )
            return {"payment": row}, [row], [check], f"Fetched Razorpay payment {payment.id}."

        if action_name == "razorpay_list_payment_refunds":
            if not params.payment_id:
                raise ParameterValidationError("payment_id is required.")
            refunds = connector.list_payment_refunds(params.payment_id, count=50)
            rows = [r.model_dump() for r in refunds]
            check = VerificationCheck(
                name="razorpay_list_payment_refunds",
                passed=True,
                detail=f"Retrieved {len(rows)} existing refund(s) for {params.payment_id}.",
            )
            return {"refunds": rows}, rows, [check], f"Verified {len(rows)} refund record(s) for {params.payment_id}."

        if action_name == "razorpay_list_orders":
            orders = connector.list_orders(count=50)
            rows = [o.model_dump() for o in orders]
            check = VerificationCheck(
                name="razorpay_list_orders",
                passed=True,
                detail=f"Retrieved {len(rows)} Razorpay order(s).",
            )
            return {"orders": rows}, rows, [check], f"Listed {len(rows)} Razorpay order(s)."

        if action_name == "razorpay_generate_report":
            payments = connector.list_payments(count=50)
            total_minor = sum(p.amount for p in payments)
            report = {
                "total_payments": len(payments),
                "total_amount_minor": total_minor,
            }
            check = VerificationCheck(
                name="razorpay_generate_report",
                passed=True,
                detail=f"Compiled summary across {len(payments)} payment(s).",
            )
            return {"report": report}, [], [check], f"Generated Razorpay report across {len(payments)} payment(s)."

        if action_name == "razorpay_create_refund":
            assert self.idempotency_manager is not None
            if not params.payment_id:
                raise ParameterValidationError("payment_id is required for refund.")
            idem = self.idempotency_manager.reserve_for_action(
                workflow=workflow,
                execution_id=execution_id,
                action_id=action_name,
            )
            refund = connector.create_refund(
                payment_id=params.payment_id,
                amount_minor=params.amount_minor,
                receipt=f"wf_{workflow.workflow_id[:24]}",
                idempotency_key=idem.idempotency_key,
            )
            # Independent post-write state verification via GET
            verified_refund = connector.get_refund(refund.id)
            verified_payment = connector.get_payment(params.payment_id)
            if verified_refund.payment_id != params.payment_id:
                raise StateVerificationError("Returned Razorpay refund does not match target payment_id.")
            if params.amount_minor is not None and verified_refund.amount != params.amount_minor:
                raise StateVerificationError(
                    f"Verified refund amount {verified_refund.amount} mismatches requested {params.amount_minor}."
                )

            self.idempotency_manager.mark_succeeded(
                idempotency_key=idem.idempotency_key,
                provider_reference_id=verified_refund.id,
                response_summary={"status": verified_refund.status, "amount": verified_refund.amount},
            )
            if self.platform_store and workflow.owner_id:
                self.platform_store.append_audit_event(
                    owner_id=workflow.owner_id,
                    merchant_account_id=workflow.merchant_account_id,
                    actor_id=workflow.owner_id,
                    event_type="execution.refund_verified",
                    resource_type="refund",
                    resource_id=verified_refund.id,
                    payload={
                        "payment_id": params.payment_id,
                        "amount_minor": verified_refund.amount,
                        "payment_amount_refunded": verified_payment.amount_refunded,
                    },
                )

            row = verified_refund.model_dump()
            check = VerificationCheck(
                name="razorpay_refund_verification",
                passed=True,
                detail=(
                    f"Verified refund {verified_refund.id} ({verified_refund.amount} {verified_refund.currency}) "
                    f"on {params.payment_id} (status={verified_refund.status})."
                ),
            )
            return (
                {"refund": row, "payment_after": verified_payment.model_dump()},
                [row],
                [check],
                f"Created & verified Razorpay refund {verified_refund.id}.",
            )

        if action_name == "razorpay_capture_payment":
            assert self.idempotency_manager is not None
            if not params.payment_id or params.amount_minor is None:
                raise ParameterValidationError("payment_id and amount_minor are required for capture.")
            idem = self.idempotency_manager.reserve_for_action(
                workflow=workflow,
                execution_id=execution_id,
                action_id=action_name,
            )
            captured = connector.capture_payment(
                payment_id=params.payment_id,
                amount_minor=params.amount_minor,
                currency=params.currency or "INR",
                idempotency_key=idem.idempotency_key,
            )
            verified_payment = connector.get_payment(captured.id)
            if not verified_payment.captured and verified_payment.status != "captured":
                raise StateVerificationError("Payment still shows uncaptured after capture API call.")

            self.idempotency_manager.mark_succeeded(
                idempotency_key=idem.idempotency_key,
                provider_reference_id=verified_payment.id,
                response_summary={"status": verified_payment.status},
            )
            row = verified_payment.model_dump()
            check = VerificationCheck(
                name="razorpay_capture_verification",
                passed=True,
                detail=f"Verified payment {verified_payment.id} is captured.",
            )
            return {"payment": row}, [row], [check], f"Captured & verified Razorpay payment {verified_payment.id}."

        raise ParameterValidationError(f"Unsupported Razorpay action '{action_name}'.")
