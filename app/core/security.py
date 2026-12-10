import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import HTTPException, status

from app.core.config import settings

_password_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def _create_token(data: dict[str, Any], expires_delta: timedelta, token_type: str) -> str:
    payload = data.copy()
    now = utcnow()
    payload.update(
        {
            "iat": now,
            "exp": now + expires_delta,
            "type": token_type,
            "jti": secrets.token_urlsafe(16),
        }
    )
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


LECTURER_SHARED_PASSWORD_PLAIN = "LEC-2026.2007.CATS"
LECTURER_SHARED_PASSWORD_HASH = None  # Will be set at startup


def _init_lecturer_password_hash():
    """Initialize the lecturer password hash at module load."""
    global LECTURER_SHARED_PASSWORD_HASH
    if LECTURER_SHARED_PASSWORD_HASH is None:
        from argon2 import PasswordHasher
        _password_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
        LECTURER_SHARED_PASSWORD_HASH = _password_hasher.hash(LECTURER_SHARED_PASSWORD_PLAIN)


def verify_lecturer_password(password: str) -> bool:
    """Verify the shared lecturer password."""
    global LECTURER_SHARED_PASSWORD_HASH
    if LECTURER_SHARED_PASSWORD_HASH is None:
        _init_lecturer_password_hash()
    try:
        from argon2 import PasswordHasher
        _password_hasher = PasswordHasher(time_cost=2, memory_cost=19456, parallelism=1)
        return _password_hasher.verify(LECTURER_SHARED_PASSWORD_HASH, password)
    except Exception:
        return False


def create_access_token(subject: str, role: str) -> str:
    return _create_token(
        {"sub": subject, "role": role},
        timedelta(minutes=settings.access_token_expire_minutes),
        "access",
    )


def create_refresh_token(subject: str, role: str) -> str:
    return _create_token(
        {"sub": subject, "role": role},
        timedelta(days=settings.refresh_token_expire_days),
        "refresh",
    )


def create_attempt_token(attempt_id: uuid.UUID, expires_delta: timedelta) -> str:
    return _create_token(
        {"sub": str(attempt_id)},
        expires_delta,
        "attempt",
    )


def decode_token(token: str, expected_type: str = "access") -> dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if payload.get("type") != expected_type:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
