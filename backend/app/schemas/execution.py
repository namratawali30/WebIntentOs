from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ExecutionStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class ExecutionLog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timestamp: datetime
    level: str
    action: str
    message: str


class ExecutionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    execution_id: str
    workflow_id: str
    status: ExecutionStatus

    started_at: datetime
    finished_at: datetime | None = None

    results: list[dict[str, Any]] = Field(default_factory=list)
    logs: list[ExecutionLog] = Field(default_factory=list)

    error_message: str | None = None