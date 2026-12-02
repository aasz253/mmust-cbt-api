from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.security import utcnow
from app.models import (
    AttemptStatus,
    ExaminationAttempt,
    ExaminationViolation,
    User,
    UserRole,
)
from app.schemas.exam import ViolationCreate, ViolationCreateResponse, ViolationOut
from app.services.monitoring import calculate_severity, warning_for
from app.utils.time import ensure_utc

router = APIRouter(prefix="/attempts", tags=["Violations"])


def _get_attempt(db: Session, attempt_id: uuid.UUID) -> ExaminationAttempt:
    attempt = db.get(ExaminationAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found")
    return attempt


@router.post("/{attempt_id}/violations", response_model=ViolationCreateResponse)
def record_violation(
    attempt_id: uuid.UUID,
    payload: ViolationCreate,
    db: Session = Depends(get_db),
    student: User = Depends(get_current_user),
) -> ViolationCreateResponse:
    if student.role != UserRole.STUDENT.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Student access required")
    attempt = _get_attempt(db, attempt_id)
    if attempt.student_id != student.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if attempt.status != AttemptStatus.IN_PROGRESS.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Violations cannot be recorded after submission",
        )

    now = utcnow()
    occurred_at = now
    if payload.occurred_at is not None:
        supplied = ensure_utc(payload.occurred_at)
        # Never trust a browser timestamp that claims to be before the attempt or in the future.
        if ensure_utc(attempt.started_at) <= supplied <= now:
            occurred_at = supplied
    severity = calculate_severity(db, attempt, payload.violation_type)
    violation = ExaminationViolation(
        attempt_id=attempt.id,
        examination_id=attempt.examination_id,
        student_id=attempt.student_id,
        violation_type=payload.violation_type,
        severity=severity,
        occurred_at=occurred_at,
        duration_seconds=payload.duration_seconds,
        details=payload.details,
        review_status="pending",
    )
    db.add(violation)
    db.flush()
    total = (
        db.scalar(
            select(func.count(ExaminationViolation.id)).where(
                ExaminationViolation.attempt_id == attempt.id
            )
        )
        or 0
    )
    db.commit()
    db.refresh(violation)
    return ViolationCreateResponse(
        recorded=True,
        violation=ViolationOut.model_validate(violation),
        total_violations=total,
        severity=severity,
        warning=warning_for(payload.violation_type),
    )


@router.get("/{attempt_id}/violations", response_model=list[ViolationOut])
def list_attempt_violations(
    attempt_id: uuid.UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> list[ViolationOut]:
    attempt = _get_attempt(db, attempt_id)
    if user.role == UserRole.STUDENT.value and attempt.student_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    if user.role not in {UserRole.STUDENT.value, UserRole.LECTURER.value}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    violations = db.scalars(
        select(ExaminationViolation)
        .where(ExaminationViolation.attempt_id == attempt_id)
        .order_by(ExaminationViolation.occurred_at.asc())
    ).all()
    return [ViolationOut.model_validate(item) for item in violations]
