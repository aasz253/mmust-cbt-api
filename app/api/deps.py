from __future__ import annotations

import uuid
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decode_token
from app.models import ExaminationAttempt, User, UserRole

bearer_scheme = HTTPBearer(auto_error=False)


def get_client_ip(request: Request) -> Optional[str]:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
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


def _load_attempt_by_token(
    credentials: Optional[HTTPAuthorizationCredentials],
    db: Session,
    *,
    expected_exam_id: Optional[uuid.UUID] = None,
    expected_attempt_id: Optional[uuid.UUID] = None,
) -> Optional[ExaminationAttempt]:
    if credentials is None:
        return None
    payload = decode_token(credentials.credentials, expected_type="attempt")
    subject = payload.get("sub")
    try:
        attempt_id = uuid.UUID(subject) if subject else None
    except (ValueError, TypeError):
        attempt_id = None
    if attempt_id is None:
        return None
    attempt = db.get(ExaminationAttempt, attempt_id)
    if attempt is None:
        return None
    if expected_exam_id is not None and attempt.examination_id != expected_exam_id:
        return None
    if expected_attempt_id is not None and attempt.id != expected_attempt_id:
        return None
    return attempt


def require_attempt(
    exam_id: uuid.UUID,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> ExaminationAttempt:
    attempt = _load_attempt_by_token(credentials, db, expected_exam_id=exam_id)
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found")
    return attempt


def require_attempt_token(
    attempt_id: uuid.UUID,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> ExaminationAttempt:
    attempt = _load_attempt_by_token(credentials, db, expected_attempt_id=attempt_id)
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found")
    return attempt
