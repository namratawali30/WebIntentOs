import logging
import os
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials

from app.core import auth_dependencies
from app.core.auth_dependencies import bearer_scheme, get_current_user
from app.core.rate_limiter import auth_rate_limiter
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.schemas.user import (
    AuthenticatedUser,
    TokenResponse,
    UserLoginRequest,
    UserPublic,
    UserRegisterRequest,
)


logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/auth",
    tags=["Authentication"],
)


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _client_ip(request: Request) -> str:
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _enforce_rate_limit(key: str, limit: int, window_seconds: int) -> None:
    allowed, retry_after = auth_rate_limiter.allow(key, limit, window_seconds)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many authentication attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )


@router.post(
    "/register",
    response_model=UserPublic,
    status_code=status.HTTP_201_CREATED,
)
def register_user(
    payload: UserRegisterRequest,
    request: Request,
) -> UserPublic:
    window = _int_env("AUTH_RATE_WINDOW_SECONDS", 60)
    limit = _int_env("AUTH_REGISTER_RATE_LIMIT", 10)
    _enforce_rate_limit(f"register:{_client_ip(request)}", limit, window)

    email = str(payload.email).strip().lower()

    existing_user = auth_dependencies.user_store.get_by_email(email)

    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user_id = str(uuid4())
    password_hash = hash_password(payload.password)
    created_at = datetime.now(timezone.utc).isoformat()

    try:
        auth_dependencies.user_store.create(
            user_id=user_id,
            email=email,
            password_hash=password_hash,
            created_at=created_at,
        )
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from None
    except sqlite3.Error:
        logger.exception("User registration database failure.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to register the account.",
        ) from None

    return UserPublic(
        user_id=user_id,
        email=email,
    )


@router.post(
    "/login",
    response_model=TokenResponse,
)
def login_user(
    payload: UserLoginRequest,
    request: Request,
) -> TokenResponse:
    email = str(payload.email).strip().lower()
    window = _int_env("AUTH_RATE_WINDOW_SECONDS", 60)
    limit = _int_env("AUTH_LOGIN_RATE_LIMIT", 10)
    _enforce_rate_limit(f"login-ip:{_client_ip(request)}", limit, window)
    _enforce_rate_limit(f"login-acct:{email}", limit, window)

    try:
        user = auth_dependencies.user_store.get_by_email(email)
    except sqlite3.Error:
        logger.exception("User login database failure.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to process login.",
        ) from None

    if user is None or not verify_password(
        payload.password,
        user["password_hash"],
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token, expires_in = create_access_token(
        user["user_id"],
    )

    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
    )


@router.post("/logout")
def logout_user(
    current_user: AuthenticatedUser = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> dict[str, str]:
    if credentials is not None:
        payload = decode_access_token(credentials.credentials)
        jti = payload.get("jti")
        exp = payload.get("exp")
        if isinstance(jti, str) and isinstance(exp, (int, float)):
            auth_dependencies.user_store.revoke_token(jti, int(exp))

    return {"message": "Logged out successfully."}


@router.get(
    "/me",
    response_model=AuthenticatedUser,
)
def get_my_profile(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    return current_user
