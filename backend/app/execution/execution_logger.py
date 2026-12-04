from datetime import datetime, timezone

from app.schemas.execution import (
    ExecutionLog,
    ExecutionRecord,
)


class ExecutionLogger:
    """Adds timestamped logs to an execution record."""

    def add(
        self,
        record: ExecutionRecord,
        level: str,
        action: str,
        message: str,
    ) -> None:

        record.logs.append(
            ExecutionLog(
                timestamp=datetime.now(timezone.utc),
                level=level,
                action=action,
                message=message,
            )
        )