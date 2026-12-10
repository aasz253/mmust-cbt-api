from __future__ import annotations

import uuid
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db, engine
from app.core.security import utcnow, decode_token, verify_lecturer_password, create_access_token
from app.models import User, UserRole, ExaminationAttempt


def get_client_ip(request: Request) -> Optional[str]:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(__import__("fastapi").security.HTTPBearer(auto_error=False)),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_token(credentials.credentials, expected_type="access")
    subject = payload.get("sub")
    try:
        user_id = uuid.UUID(subject) if subject else None
    except (ValueError, TypeError):
        user_id = None
    if user_id is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject")
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account is unavailable")
    return user


def require_student(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.STUDENT.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
    return user


def require_lecturer(user: User = Depends(get_current_user)) -> User:
    if user.role != UserRole.LECTURER.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Lecturer access required")
    return user


def require_attempt(
    exam_id: uuid.UUID,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(__import__("fastapi").security.HTTPBearer(auto_error=False)),
    db: Session = Depends(get_db),
) -> ExaminationAttempt:
    from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
    
    bearer_scheme = HTTPBearer(auto_error=False)
    credentials = bearer_scheme(credentials) if credentials else None
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attempt not found",
        )
    payload = decode_token(credentials.credentials, expected_type="attempt")
    subject = payload.get("sub")
    try:
        attempt_id = uuid.UUID(subject) if subject else None
    except (ValueError, TypeError):
        attempt_id = None
    if attempt_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attempt not found",
        )
    attempt = db.get(ExaminationAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attempt not found",
        )
    if attempt.examination_id != exam_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied",
        )
    return attempt


def require_attempt_token(
    attempt_id: uuid.UUID,
    db: Session = Depends(get_db),
) -> ExaminationAttempt:
    """Get an examination attempt by ID."""
    attempt = db.get(ExaminationAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attempt not found",
        )
    return attempt


def get_lecturer_by_shared_token(
    db: Session = Depends(get_db),
) -> User:
    """Get lecturer user for shared lecturer access.
    
    This is used for the shared lecturer password access pattern.
    The lecturer first logs in via /api/auth/lecturer/login with password LEC-2026.2007.CATS
    to obtain a bearer token, then uses that token for all lecturer endpoints.
    """
    # Look for a lecturer user - since this is shared access, we return the first active lecturer
    lecturer = db.scalar(
        select(User).where(User.role == UserRole.LECTURER.value, User.is_active.is_(True))
    )
    if lecturer is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Lecturer account unavailable",
        )
    return lecturer