from typing import Any

from playwright.async_api import (
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
)


class ClarificationRequiredError(ValueError):
    """Raised when an instruction requires explicit user clarification before planning."""

    def __init__(
        self,
        exception_type: str,
        message: str,
        clarification_questions: list[str],
        suggested_options: list[dict[str, str]],
        original_prompt: str,
    ) -> None:
        super().__init__(message)
        self.exception_type = exception_type
        self.message = message
        self.clarification_questions = clarification_questions
        self.suggested_options = suggested_options
        self.original_prompt = original_prompt

    def to_detail(self) -> dict[str, Any]:
        return {
            "code": "clarification_required",
            "exception_type": self.exception_type,
            "message": self.message,
            "clarification_questions": self.clarification_questions,
            "suggested_options": self.suggested_options,
            "original_prompt": self.original_prompt,
        }


class ExceptionClassifier:
    """Classifies planning and execution exceptions into safe, actionable categories."""

    DEFAULT_DATE_OPTIONS = [
        {
            "label": "November 2026",
            "prompt_suffix": "from 1 November 2026 to 30 November 2026",
        },
        {
            "label": "December 2026",
            "prompt_suffix": "from 1 December 2026 to 31 December 2026",
        },
        {
            "label": "Today",
            "prompt_suffix": "today",
        },
        {
            "label": "Last 7 days",
            "prompt_suffix": "last 7 days",
        },
    ]

    @classmethod
    def missing_date_range(cls, original_prompt: str) -> ClarificationRequiredError:
        return ClarificationRequiredError(
            exception_type="missing_date_range",
            message=(
                "A date range is required. WebIntentOS refuses to guess unbounded "
                "operational time periods—please select or specify the dates to inspect."
            ),
            clarification_questions=[
                "Which date range should WebIntentOS apply to this workflow?",
            ],
            suggested_options=cls.DEFAULT_DATE_OPTIONS,
            original_prompt=original_prompt,
        )

    @staticmethod
    def classify_execution_error(exc: Exception) -> tuple[str, str]:
        if isinstance(exc, PlaywrightTimeoutError):
            return (
                "browser_timeout",
                "Browser operation timed out while interacting with the dashboard.",
            )

        if isinstance(exc, PlaywrightError):
            return (
                "session_crash",
                "Browser execution encountered an unexpected session error.",
            )

        if isinstance(exc, RuntimeError):
            cleaned = " ".join(str(exc).split())[:300]
            lowered = cleaned.lower()
            if "untrusted destination" in lowered or "redirect" in lowered:
                return ("navigation_blocked", cleaned)
            if "missing or unavailable" in lowered:
                return ("selector_missing", cleaned)
            return ("execution_runtime_error", cleaned or "Workflow execution failed.")

        if isinstance(exc, ValueError):
            cleaned = " ".join(str(exc).split())[:300]
            return ("validation_error", cleaned or "Invalid execution state or data.")

        return (
            "internal_error",
            "Workflow execution failed due to an internal error.",
        )
