import logging

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.schemas.user import AuthenticatedUser
from app.storage.user_store import UserStore
from app.core.security import decode_access_token


logger = logging.getLogger(__name__)

bearer_scheme = HTTPBearer(auto_error=False)

user_store = UserStore()


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(
        bearer_scheme
    ),
) -> AuthenticatedUser:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required or token is invalid.",
        headers={"WWW-Authenticate": "Bearer"},
    )

    if credentials is None:
        raise unauthorized

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = payload.get("sub")
        jti = payload.get("jti")

        if not isinstance(user_id, str) or not user_id:
            raise unauthorized

        if not isinstance(jti, str) or not jti or user_store.is_token_revoked(jti):
            raise unauthorized

        user = user_store.get_by_id(user_id)

        if user is None:
            raise unauthorized

        return AuthenticatedUser(
            user_id=user["user_id"],
            email=user["email"],
        )

    except jwt.InvalidTokenError:
        raise unauthorized from None