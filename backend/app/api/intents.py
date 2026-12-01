
from fastapi import APIRouter, HTTPException

from app.core.intent_service import IntentService
from app.providers.rule_based import RuleBasedIntentProvider
from app.schemas.intent import (
    IntentParseRequest,
    IntentParseResponse,
)

router = APIRouter(
    prefix="/api/intents",
    tags=["Intent Processing"],
)

provider = RuleBasedIntentProvider()

intent_service = IntentService(
    provider=provider,
)

@router.post(
    "/parse",
    response_model=IntentParseResponse,
)
def parse_intent(
    request: IntentParseRequest,
) -> IntentParseResponse:

    try:
        return intent_service.parse(request)

    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    except Exception as exc:
        raise HTTPException(
            status_code=500,
            detail="Unable to process the intent.",
        ) from exc