from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_lecturer
from app.core.database import get_db
from app.core.security import utcnow
from app.models import (
    AttemptStatus,
    Examination,
    ExaminationAttempt,
    ExaminationViolation,
    Question,
    StudentAnswer,
    User,
)
from app.schemas.exam import ViolationOut
from app.schemas.lecturer import (
    AttemptAnswerDetail,
    AttemptDetail,
    AttemptListResponse,
    ViolationListResponse,
    ViolationMonitorRow,
    ViolationReviewRequest,
)
from app.schemas.lecturer_extra import ViolationReviewAllRequest
from app.services.audit import write_audit
from app.services.exam_results import finalize_expired_attempts
from app.services.lecturer_views import attempt_to_row, exam_to_out
from app.utils.time import ensure_utc

router = APIRouter(prefix="/lecturer", tags=["Lecturer monitoring"])

SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3}


def _latest_exam(db: Session, exam_id: Optional[uuid.UUID]) -> Optional[Examination]:
    if exam_id:
        exam = db.scalar(
            select(Examination)
            .where(Examination.id == exam_id)
            .options(selectinload(Examination.course))
        )
        if exam is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Examination not found")
        return exam
    return db.scalar(
        select(Examination)
        .where(Examination.status == "published")
        .options(selectinload(Examination.course))
        .order_by(Examination.starts_at.desc())
    ) or db.scalar(
        select(Examination)
        .options(selectinload(Examination.course))
        .order_by(Examination.created_at.desc())
    )


@router.get("/attempts", response_model=AttemptListResponse)
def list_attempts(
    examination_id: Optional[uuid.UUID] = None,
    status_filter: Optional[str] = Query(default=None, alias="status"),
    search: Optional[str] = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> AttemptListResponse:
    finalize_expired_attempts(db)
    exam = _latest_exam(db, examination_id)
    if exam is None:
        return AttemptListResponse(attempts=[], total=0, examination=None)
    query = (
        select(ExaminationAttempt)
        .join(ExaminationAttempt.examination)
        .outerjoin(User, ExaminationAttempt.student_id == User.id)
        .where(ExaminationAttempt.examination_id == exam.id)
        .options(
            selectinload(ExaminationAttempt.student).selectinload(User.student_profile),
            selectinload(ExaminationAttempt.result),
        )
    )
    if status_filter:
        query = query.where(ExaminationAttempt.status == status_filter)
    if search:
        term = f"%{search.strip()}%"
        query = query.where(
            or_(
                User.full_name.ilike(term),
                User.registration_number.ilike(term),
                ExaminationAttempt.candidate_full_name.ilike(term),
                ExaminationAttempt.candidate_registration_number.ilike(term),
            )
        )
    attempts = db.scalars(
        query.order_by(
            (ExaminationAttempt.status == AttemptStatus.IN_PROGRESS.value).desc(),
            User.full_name.asc(),
        )
    ).all()
    rows = [attempt_to_row(db, attempt) for attempt in attempts]
    return AttemptListResponse(
        attempts=rows, total=len(rows), examination=exam_to_out(db, exam)
    )


@router.get("/attempts/{attempt_id}", response_model=AttemptDetail)
def attempt_detail(
    attempt_id: uuid.UUID,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> AttemptDetail:
    attempt = db.scalar(
        select(ExaminationAttempt)
        .where(ExaminationAttempt.id == attempt_id)
        .options(
            selectinload(ExaminationAttempt.student).selectinload(User.student_profile),
            selectinload(ExaminationAttempt.result),
            selectinload(ExaminationAttempt.answers),
            selectinload(ExaminationAttempt.violations),
            selectinload(ExaminationAttempt.examination).selectinload(Examination.course),
        )
    )
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found")
    question_ids = [uuid.UUID(question_id) for question_id in attempt.question_order]
    questions = {
        question.id: question
        for question in db.scalars(
            select(Question)
            .where(Question.id.in_(question_ids))
            .options(selectinload(Question.options))
        ).all()
    }
    answers = {answer.question_id: answer for answer in attempt.answers}
    answer_details: list[AttemptAnswerDetail] = []
    for number, question_id in enumerate(question_ids, start=1):
        question = questions.get(question_id)
        if question is None:
            continue
        answer = answers.get(question_id)
        selected = None
        selected_label = None
        if answer and answer.selected_option_id:
            selected_option = next(
                (option for option in question.options if option.id == answer.selected_option_id),
                None,
            )
            if selected_option:
                selected = selected_option.option_text
                selected_label = selected_option.label
        answer_details.append(
            AttemptAnswerDetail(
                question_id=question_id,
                question_number=number,
                question_text=question.question_text,
                selected_option=selected,
                selected_label=selected_label,
                answered_at=ensure_utc(answer.answered_at) if answer and answer.answered_at else None,
                is_flagged=answer.is_flagged if answer else False,
            )
        )

    violation_groups: dict[str, list[ExaminationViolation]] = {}
    for violation in attempt.violations:
        violation_groups.setdefault(violation.violation_type, []).append(violation)
    violations = [
        ViolationMonitorRow(
            id=items[0].id,
            attempt_id=attempt.id,
            student_id=attempt.student_id or attempt.id,
            student_name=attempt.candidate_full_name or (attempt.student.full_name if attempt.student else "Unknown student"),
            registration_number=attempt.candidate_registration_number or (attempt.student.registration_number if attempt.student else None),
            violation_type=violation_type,
            severity=max(items, key=lambda item: SEVERITY_RANK.get(item.severity, 0)).severity,
            occurrences=len(items),
            first_occurrence=min(ensure_utc(item.occurred_at) for item in items),
            last_occurrence=max(ensure_utc(item.occurred_at) for item in items),
            examination_status=attempt.status,
            review_status="pending" if any(item.review_status == "pending" for item in items) else items[-1].review_status,
            reviewed_at=items[-1].reviewed_at,
            review_notes=items[-1].review_notes,
        )
        for violation_type, items in violation_groups.items()
    ]
    return AttemptDetail(
        attempt=attempt_to_row(db, attempt),
        answers=answer_details,
        violations=violations,
    )


@router.get("/violations", response_model=ViolationListResponse)
def list_violations(
    examination_id: Optional[uuid.UUID] = None,
    student_id: Optional[uuid.UUID] = None,
    violation_type: Optional[str] = None,
    severity: Optional[str] = None,
    review_status: Optional[str] = None,
    date_from: Optional[datetime] = None,
    date_to: Optional[datetime] = None,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> ViolationListResponse:
    finalize_expired_attempts(db)
    query = (
        select(ExaminationViolation, User, ExaminationAttempt)
        .outerjoin(User, ExaminationViolation.student_id == User.id)
        .join(
            ExaminationAttempt,
            ExaminationViolation.attempt_id == ExaminationAttempt.id,
        )
    )
    if examination_id:
        query = query.where(ExaminationViolation.examination_id == examination_id)
    if student_id:
        query = query.where(ExaminationViolation.student_id == student_id)
    if violation_type:
        query = query.where(ExaminationViolation.violation_type == violation_type)
    if severity:
        query = query.where(ExaminationViolation.severity == severity)
    if review_status:
        query = query.where(ExaminationViolation.review_status == review_status)
    if date_from:
        query = query.where(ExaminationViolation.occurred_at >= date_from)
    if date_to:
        query = query.where(ExaminationViolation.occurred_at <= date_to)

    records = db.execute(
        query.order_by(ExaminationViolation.occurred_at.desc())
    ).all()
    grouped: dict[tuple[uuid.UUID, str], list[tuple]] = {}
    for violation, student, attempt in records:
        grouped.setdefault((violation.attempt_id, violation.violation_type), []).append(
            (violation, student, attempt)
        )

    rows: list[ViolationMonitorRow] = []
    for (attempt_id, violation_type), items in grouped.items():
        violations = [item[0] for item in items]
        student = items[0][1]
        attempt = items[0][2]
        review_status_value = (
            "escalated"
            if any(item.review_status == "escalated" for item in violations)
            else "pending"
            if any(item.review_status == "pending" for item in violations)
            else "reviewed"
        )
        latest = max(violations, key=lambda item: ensure_utc(item.occurred_at))
        rows.append(
            ViolationMonitorRow(
                id=violations[0].id,
                attempt_id=attempt_id,
                student_id=student.id if student else attempt.id,
                student_name=student.full_name if student else (attempt.candidate_full_name or "Candidate"),
                registration_number=(student.registration_number if student else None) or attempt.candidate_registration_number,
                violation_type=violation_type,
                severity=max(
                    violations, key=lambda item: SEVERITY_RANK.get(item.severity, 0)
                ).severity,
                occurrences=len(violations),
                first_occurrence=min(ensure_utc(item.occurred_at) for item in violations),
                last_occurrence=max(ensure_utc(item.occurred_at) for item in violations),
                examination_status=attempt.status,
                review_status=review_status_value,
                reviewed_at=latest.reviewed_at,
                review_notes=latest.review_notes,
            )
        )
    rows.sort(key=lambda row: row.last_occurrence, reverse=True)
    return ViolationListResponse(violations=rows, total=len(rows))


@router.get("/violations/attempts/{attempt_id}/timeline", response_model=list[ViolationOut])
def violation_timeline(
    attempt_id: uuid.UUID,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> list[ViolationOut]:
    attempt = db.get(ExaminationAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found")
    violations = db.scalars(
        select(ExaminationViolation)
        .where(ExaminationViolation.attempt_id == attempt_id)
        .order_by(ExaminationViolation.occurred_at.asc())
    ).all()
    return [ViolationOut.model_validate(item) for item in violations]


@router.patch("/violations/{violation_id}/review", response_model=ViolationOut)
def review_violation(
    violation_id: uuid.UUID,
    payload: ViolationReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> ViolationOut:
    violation = db.get(ExaminationViolation, violation_id)
    if violation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Violation not found")
    violation.review_status = payload.review_status
    violation.review_notes = payload.notes
    violation.reviewed_by = lecturer.id
    violation.reviewed_at = utcnow()
    write_audit(
        db,
        actor_id=lecturer.id,
        action="VIOLATION_REVIEWED",
        entity_type="violation",
        entity_id=str(violation.id),
        details={"review_status": payload.review_status},
        request=request,
    )
    db.commit()
    db.refresh(violation)
    return ViolationOut.model_validate(violation)


@router.post("/violations/attempts/{attempt_id}/review")
def review_attempt_violations(
    attempt_id: uuid.UUID,
    payload: ViolationReviewAllRequest,
    request: Request,
    violation_type: Optional[str] = None,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    attempt = db.get(ExaminationAttempt, attempt_id)
    if attempt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attempt not found")
    query = select(ExaminationViolation).where(ExaminationViolation.attempt_id == attempt_id)
    if violation_type:
        query = query.where(ExaminationViolation.violation_type == violation_type)
    violations = db.scalars(query).all()
    for violation in violations:
        violation.review_status = payload.review_status
        violation.review_notes = payload.notes
        violation.reviewed_by = lecturer.id
        violation.reviewed_at = utcnow()
    write_audit(
        db,
        actor_id=lecturer.id,
        action="VIOLATIONS_BATCH_REVIEWED",
        entity_type="attempt",
        entity_id=str(attempt_id),
        details={"count": len(violations), "review_status": payload.review_status},
        request=request,
    )
    db.commit()
    return {"updated": len(violations), "review_status": payload.review_status}
