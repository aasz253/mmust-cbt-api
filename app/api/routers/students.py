from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_student
from app.core.database import get_db
from app.core.security import utcnow
from app.models import (
    AttemptStatus,
    Examination,
    ExaminationAttempt,
    ExaminationResult,
    ExaminationViolation,
    User,
    UserRole,
)
from app.schemas.auth import UserMe
from app.schemas.exam import ResultPublic
from app.schemas.student import (
    HistoryItem,
    StudentExaminationsResponse,
    StudentHistoryResponse,
    StudentMeResponse,
    StudentResultsResponse,
    StudentStats,
)
from app.services.exam_delivery import get_result
from app.services.exam_results import finalize_expired_attempts
from app.services.serializers import build_exam_summary, build_result_public
from app.utils.time import ensure_utc

router = APIRouter(prefix="/students", tags=["Students"])


def _student_attempts(db: Session, student_id):
    return {
        attempt.examination_id: attempt
        for attempt in db.scalars(
            select(ExaminationAttempt)
            .where(ExaminationAttempt.student_id == student_id)
            .options(selectinload(ExaminationAttempt.result))
        ).all()
    }


@router.get("/me", response_model=StudentMeResponse)
def student_me(
    db: Session = Depends(get_db), student: User = Depends(require_student)
) -> StudentMeResponse:
    finalize_expired_attempts(db)
    now = utcnow()
    available = db.scalar(
        select(func.count(Examination.id)).where(
            Examination.status == "published",
            Examination.starts_at <= now,
            Examination.closes_at >= now,
        )
    ) or 0
    attempts = list(
        db.scalars(
            select(ExaminationAttempt)
            .where(ExaminationAttempt.student_id == student.id)
            .options(selectinload(ExaminationAttempt.result))
        ).all()
    )
    completed = sum(
        1 for attempt in attempts if attempt.status != AttemptStatus.IN_PROGRESS.value
    )
    released = [
        attempt.result.percentage
        for attempt in attempts
        if attempt.result
        and attempt.examination
        and attempt.examination.results_released
    ]
    return StudentMeResponse(
        user=UserMe.model_validate(student),
        stats=StudentStats(
            examinations_available=available,
            completed=completed,
            results_released=len(released),
            average_percentage=round(sum(released) / len(released), 2) if released else None,
        ),
    )


@router.get("/examinations", response_model=StudentExaminationsResponse)
def student_examinations(
    db: Session = Depends(get_db), student: User = Depends(require_student)
) -> StudentExaminationsResponse:
    finalize_expired_attempts(db)
    attempts = _student_attempts(db, student.id)
    examinations = db.scalars(
        select(Examination)
        .where(Examination.status.in_(["published", "closed"]))
        .options(
            selectinload(Examination.course),
            selectinload(Examination.creator).selectinload(User.lecturer_profile),
        )
        .order_by(Examination.starts_at.desc())
    ).all()
    items = [
        build_exam_summary(exam, attempts.get(exam.id))
        for exam in examinations
    ]
    return StudentExaminationsResponse(examinations=items, total=len(items))


@router.get("/examinations/by-course/{course_code}", response_model=StudentExaminationsResponse)
def student_examinations_by_course(
    course_code: str,
    db: Session = Depends(get_db), student: User = Depends(require_student)
) -> StudentExaminationsResponse:
    finalize_expired_attempts(db)
    # Find course ID by code
    from app.models import Course
    course = db.scalar(select(Course).where(Course.code == course_code))
    if course is None:
        return StudentExaminationsResponse(examinations=[], total=0)
    
    examinations = db.scalars(
        select(Examination)
        .where(
            Examination.course_id == course.id,
            Examination.status.in_(["published", "closed"]),
        )
        .options(
            selectinload(Examination.course),
            selectinload(Examination.creator).selectinload(User.lecturer_profile),
        )
        .order_by(Examination.starts_at.desc())
    ).all()
    # Get student's attempts for these exams
    attempts_dict = {}
    if student.id:
        attempts = db.scalars(
            select(ExaminationAttempt)
            .where(ExaminationAttempt.student_id == student.id)
            .options(selectinload(ExaminationAttempt.result))
        ).all()
        attempts_dict = {
            attempt.examination_id: attempt
            for attempt in attempts
        }
    
    items = [
        build_exam_summary(exam, attempts_dict.get(exam.id))
        for exam in examinations
    ]
    return StudentExaminationsResponse(examinations=items, total=len(items))


@router.get("/results", response_model=StudentResultsResponse)
def student_results(
    db: Session = Depends(get_db), student: User = Depends(require_student)
) -> StudentResultsResponse:
    finalize_expired_attempts(db)
    attempts = db.scalars(
        select(ExaminationAttempt)
        .where(
            ExaminationAttempt.student_id == student.id,
            ExaminationAttempt.status != AttemptStatus.IN_PROGRESS.value,
        )
        .options(
            selectinload(ExaminationAttempt.examination).selectinload(Examination.course),
            selectinload(ExaminationAttempt.result),
        )
        .order_by(ExaminationAttempt.submitted_at.desc())
    ).all()
    results: list[ResultPublic] = []
    for attempt in attempts:
        if (
            attempt.result is not None
            and attempt.examination is not None
            and attempt.examination.results_released
        ):
            results.append(build_result_public(db, attempt.examination, attempt, attempt.result))
    return StudentResultsResponse(results=results, total=len(results))


@router.get("/history", response_model=StudentHistoryResponse)
def student_history(
    db: Session = Depends(get_db), student: User = Depends(require_student)
) -> StudentHistoryResponse:
    finalize_expired_attempts(db)
    attempts = db.scalars(
        select(ExaminationAttempt)
        .where(ExaminationAttempt.student_id == student.id)
        .options(
            selectinload(ExaminationAttempt.examination).selectinload(Examination.course),
            selectinload(ExaminationAttempt.result),
        )
        .order_by(ExaminationAttempt.started_at.desc())
    ).all()
    history: list[HistoryItem] = []
    for attempt in attempts:
        exam = attempt.examination
        result = attempt.result
        released = bool(exam and exam.results_released)
        violations = (
            db.scalar(
                select(func.count(ExaminationViolation.id)).where(
                    ExaminationViolation.attempt_id == attempt.id
                )
            )
            or 0
        )
        history.append(
            HistoryItem(
                attempt_id=attempt.id,
                examination_id=attempt.examination_id,
                examination_title=exam.title if exam else "",
                course_code=exam.course.code if exam and exam.course else "",
                course_title=exam.course.title if exam and exam.course else "",
                status=attempt.status,
                started_at=ensure_utc(attempt.started_at),
                submitted_at=ensure_utc(attempt.submitted_at) if attempt.submitted_at else None,
                score=result.score if result and released else None,
                total_marks=result.total_marks if result and released else None,
                percentage=result.percentage if result and released else None,
                grade=result.grade if result and released else None,
                passed=result.passed if result and released else None,
                results_released=released,
                violations=violations,
            )
        )
    return StudentHistoryResponse(history=history, total=len(history))


@router.get("/me/history", response_model=StudentHistoryResponse, include_in_schema=False)
def student_history_alias(
    db: Session = Depends(get_db), student: User = Depends(require_student)
) -> StudentHistoryResponse:
    return student_history(db=db, student=student)
