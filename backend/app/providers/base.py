
from typing import Protocol

from app.schemas.intent import (
    IntentParseRequest,
    IntentParseResponse,
)

class IntentProvider(Protocol):
    """Contract for all intent interpretation providers."""

    def parse(
        self,
        request: IntentParseRequest,
    ) -> IntentParseResponse:
        """Convert a user prompt into a structured intent."""
        ...