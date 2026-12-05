from app.schemas.analytics import AnalyticsSummaryResponse
from app.schemas.execution import ExecutionStatus
from app.schemas.workflow import WorkflowStatus
from app.storage.execution_store import ExecutionStore
from app.storage.template_store import TemplateStore
from app.storage.workflow_store import WorkflowStore


class AnalyticsService:
    """Computes operational metrics strictly from persisted workflow and execution records."""

    MANUAL_STEPS_PER_ACTION = 5

    def __init__(
        self,
        workflow_store: WorkflowStore,
        execution_store: ExecutionStore,
        template_store: TemplateStore,
    ) -> None:
        self.workflow_store = workflow_store
        self.execution_store = execution_store
        self.template_store = template_store

    def summarize_for_owner(self, owner_id: str) -> AnalyticsSummaryResponse:
        workflows = self.workflow_store.list_by_owner(owner_id, limit=500)
        templates = self.template_store.list_by_owner(owner_id, limit=500)

        pending = sum(1 for w in workflows if w.status == WorkflowStatus.PENDING_APPROVAL)
        approved = sum(1 for w in workflows if w.status == WorkflowStatus.APPROVED)
        rejected = sum(1 for w in workflows if w.status == WorkflowStatus.REJECTED)

        executions = []
        for workflow in workflows:
            executions.extend(self.execution_store.list_by_workflow(workflow.workflow_id))

        completed = [e for e in executions if e.status == ExecutionStatus.COMPLETED]
        failed = [e for e in executions if e.status == ExecutionStatus.FAILED]

        total_exec = len(executions)
        success_rate = round((len(completed) / total_exec) * 100, 1) if total_exec > 0 else 0.0

        durations: list[int] = []
        records_processed = 0
        actions_executed = 0

        for record in executions:
            if record.evidence is not None:
                if record.evidence.total_duration_ms > 0:
                    durations.append(record.evidence.total_duration_ms)
                records_processed += record.evidence.source_records_count
            elif record.finished_at is not None and record.started_at is not None:
                delta_ms = int((record.finished_at - record.started_at).total_seconds() * 1000)
                if delta_ms > 0:
                    durations.append(delta_ms)

            if record.status == ExecutionStatus.COMPLETED:
                actions_executed += len(record.results)

        avg_duration_ms = int(sum(durations) / len(durations)) if durations else 0
        estimated_manual_steps = actions_executed * self.MANUAL_STEPS_PER_ACTION

        return AnalyticsSummaryResponse(
            total_workflows=len(workflows),
            pending_workflows=pending,
            approved_workflows=approved,
            rejected_workflows=rejected,
            total_executions=total_exec,
            completed_executions=len(completed),
            failed_executions=len(failed),
            success_rate_percent=success_rate,
            avg_execution_duration_ms=avg_duration_ms,
            total_records_processed=records_processed,
            total_actions_executed=actions_executed,
            templates_count=len(templates),
            estimated_manual_steps_avoided=estimated_manual_steps,
            estimation_methodology=(
                "Estimated at 5 manual UI steps per completed action "
                "(dashboard navigation, filter selection, date entry, filter trigger, "
                "and table record extraction). All other counts and timings are measured."
            ),
        )
