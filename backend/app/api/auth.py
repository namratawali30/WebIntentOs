import logging
import sqlite3
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.auth_dependencies import user_store, get_current_user
from app.core.security import (
    create_access_token,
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


@router.post(
    "/register",
    response_model=UserPublic,
    status_code=status.HTTP_201_CREATED,
)
def register_user(
    request: UserRegisterRequest,
) -> UserPublic:
    email = str(request.email).strip().lower()

    existing_user = user_store.get_by_email(email)

    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user_id = str(uuid4())
    password_hash = hash_password(request.password)
    created_at = datetime.now(timezone.utc).isoformat()

    try:
        user_store.create(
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
    request: UserLoginRequest,
) -> TokenResponse:
    email = str(request.email).strip().lower()

    try:
        user = user_store.get_by_email(email)
    except sqlite3.Error:
        logger.exception("User login database failure.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to process login.",
        ) from None

    if user is None or not verify_password(
        request.password,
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


@router.get(
    "/me",
    response_model=AuthenticatedUser,
)
def get_my_profile(
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    return current_user