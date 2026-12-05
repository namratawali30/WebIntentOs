from fastapi import APIRouter, Depends, HTTPException

from app.core.auth_dependencies import get_current_user
from app.core.intent_service import IntentService
from app.core.rate_limiter import enforce_rate_limit
from app.providers.rule_based import RuleBasedIntentProvider
from app.schemas.intent import (
    IntentParseRequest,
    IntentParseResponse,
)
from app.schemas.user import AuthenticatedUser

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
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> IntentParseResponse:
    enforce_rate_limit(
        f"intents:{current_user.user_id}",
        "INTENT_RATE_LIMIT",
        default_limit=60,
    )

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
