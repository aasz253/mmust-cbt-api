from __future__ import annotations

from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import utcnow
from app.models import (
    Examination,
    ExaminationAttempt,
    ExaminationResult,
    ExaminationViolation,
    User,
)
from app.schemas.exam import ExamDetail, ExamSummary, ResultPublic
from app.utils.time import ensure_utc


def exam_total_marks(exam: Examination) -> int:
    return exam.question_count * exam.marks_per_question


def build_exam_summary(
    exam: Examination,
    attempt: Optional[ExaminationAttempt] = None,
    *,
    include_own_score: bool = False,
) -> ExamSummary:
    result = attempt.result if attempt else None
    visible = bool(result and (exam.results_released or include_own_score))
    return ExamSummary(
        id=exam.id,
        title=exam.title,
        academic_year=exam.academic_year,
        semester=exam.semester,
        duration_minutes=exam.duration_minutes,
        question_count=exam.question_count,
        marks_per_question=exam.marks_per_question,
        total_marks=exam_total_marks(exam),
        pass_mark_percentage=exam.pass_mark_percentage,
        starts_at=ensure_utc(exam.starts_at),
        closes_at=ensure_utc(exam.closes_at),
        status=exam.status,
        results_released=exam.results_released,
        course=exam.course,
        attempt_status=attempt.status if attempt else None,
        score=result.score if visible else None,
        percentage=result.percentage if visible else None,
        grade=result.grade if visible else None,
    )


def build_exam_detail(
    exam: Examination,
    attempt: Optional[ExaminationAttempt] = None,
    *,
    include_own_score: bool = False,
) -> ExamDetail:
    summary = build_exam_summary(exam, attempt, include_own_score=include_own_score)
    lecturer = exam.creator
    return ExamDetail(
        **summary.model_dump(),
        instructions=exam.instructions,
        randomize_questions=exam.randomize_questions,
        randomize_options=exam.randomize_options,
        lecturer_name=lecturer.full_name if lecturer else None,
        lecturer_email=lecturer.email if lecturer else None,
        lecturer_phone=(
            lecturer.lecturer_profile.phone
            if lecturer and lecturer.lecturer_profile
            else None
        ),
        lecture_room=(
            lecturer.lecturer_profile.office
            if lecturer and lecturer.lecturer_profile and lecturer.lecturer_profile.office
            else ""
        ),
    )


def build_result_public(
    db: Session,
    exam: Examination,
    attempt: ExaminationAttempt,
    result: ExaminationResult,
) -> ResultPublic:
    violations = (
        db.scalar(
            select(func.count(ExaminationViolation.id)).where(
                ExaminationViolation.attempt_id == attempt.id
            )
        )
        or 0
    )
    return ResultPublic(
        examination_title=exam.title,
        course_code=exam.course.code,
        course_title=exam.course.title,
        score=result.score,
        total_marks=result.total_marks,
        percentage=result.percentage,
        grade=result.grade,
        passed=result.passed,
        pass_mark_percentage=exam.pass_mark_percentage,
        submitted_at=ensure_utc(result.submitted_at),
        time_spent_seconds=result.time_spent_seconds,
        results_released=exam.results_released,
        attempt_status=attempt.status,
        violation_count=violations,
    )


def get_attempt_for_student(
    db: Session, exam_id, student: User
) -> Optional[ExaminationAttempt]:
    return db.scalar(
        select(ExaminationAttempt).where(
            ExaminationAttempt.examination_id == exam_id,
            ExaminationAttempt.student_id == student.id,
        )
    )
