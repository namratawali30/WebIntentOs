import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import (
    InvalidHashError,
    VerificationError,
    VerifyMismatchError,
)
from dotenv import load_dotenv


BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_DIRECTORY / ".env")

JWT_ALGORITHM = "HS256"

password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=2,
)


def get_secret_key() -> str:
    secret_key = os.getenv("WEBINTENTOS_SECRET_KEY")

    if not secret_key or len(secret_key) < 32:
        raise RuntimeError(
            "WEBINTENTOS_SECRET_KEY must be configured "
            "with at least 32 characters."
        )

    return secret_key


def get_token_expiry_minutes() -> int:
    raw_value = os.getenv(
        "JWT_ACCESS_TOKEN_EXPIRE_MINUTES",
        "30",
    )

    try:
        minutes = int(raw_value)
    except ValueError as exc:
        raise RuntimeError(
            "JWT_ACCESS_TOKEN_EXPIRE_MINUTES must be an integer."
        ) from exc

    if not 1 <= minutes <= 1440:
        raise RuntimeError(
            "JWT access-token expiry must be between 1 and 1440 minutes."
        )

    return minutes


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(
    password: str,
    password_hash: str,
) -> bool:
    try:
        return password_hasher.verify(
            password_hash,
            password,
        )
    except (
        VerifyMismatchError,
        VerificationError,
        InvalidHashError,
    ):
        return False


def create_access_token(user_id: str) -> tuple[str, int]:
    expires_in = get_token_expiry_minutes()

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=expires_in)

    payload: dict[str, Any] = {
        "sub": user_id,
        "jti": str(uuid4()),
        "iat": now,
        "exp": expires_at,
        "type": "access",
    }

    token = jwt.encode(
        payload,
        get_secret_key(),
        algorithm=JWT_ALGORITHM,
    )

    return token, expires_in * 60


def decode_access_token(token: str) -> dict[str, Any]:
    payload = jwt.decode(
        token,
        get_secret_key(),
        algorithms=[JWT_ALGORITHM],
        options={
            "require": ["sub", "exp", "iat", "jti"],
        },
    )

    if payload.get("type") != "access":
        raise jwt.InvalidTokenError("Invalid token type.")

    return payload