
from app.providers.base import IntentProvider
from app.schemas.intent import (
    IntentParseRequest,
    IntentParseResponse,
)


class IntentService:
    """
    Coordinates natural-language intent interpretation.

    Action authorization is handled separately by
    the Workflow Registry.
    """

    def __init__(self, provider: IntentProvider):
        self.provider = provider

    def parse(
        self,
        request: IntentParseRequest,
    ) -> IntentParseResponse:

        return self.provider.parse(request)
