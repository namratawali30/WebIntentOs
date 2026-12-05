from pydantic import BaseModel, ConfigDict


class AnalyticsSummaryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_workflows: int
    pending_workflows: int
    approved_workflows: int
    rejected_workflows: int
    total_executions: int
    completed_executions: int
    failed_executions: int
    success_rate_percent: float
    avg_execution_duration_ms: int
    total_records_processed: int
    total_actions_executed: int
    templates_count: int
    estimated_manual_steps_avoided: int
    estimation_methodology: str
