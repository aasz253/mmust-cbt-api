from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import utcnow
from app.models import (
    Examination,
    ExaminationAttempt,
    ExaminationResult,
    ExaminationViolation,
    Question,
)
from app.schemas.lecturer import LecturerExamOut, AttemptMonitorRow
from app.services.grading import normalize_scale
from app.utils.time import ensure_utc, seconds_remaining


def exam_to_out(db: Session, exam: Examination) -> LecturerExamOut:
    available = (
        db.scalar(
            select(func.count(Question.id)).where(
                Question.course_id == exam.course_id, Question.is_active.is_(True)
            )
        )
        or 0
    )
    attempt_count = (
        db.scalar(
            select(func.count(ExaminationAttempt.id)).where(
                ExaminationAttempt.examination_id == exam.id
            )
        )
        or 0
    )
    return LecturerExamOut(
        id=exam.id,
        title=exam.title,
        academic_year=exam.academic_year,
        semester=exam.semester,
        instructions=exam.instructions,
        duration_minutes=exam.duration_minutes,
        starts_at=ensure_utc(exam.starts_at),
        closes_at=ensure_utc(exam.closes_at),
        question_count=exam.question_count,
        marks_per_question=exam.marks_per_question,
        pass_mark_percentage=exam.pass_mark_percentage,
        randomize_questions=exam.randomize_questions,
        randomize_options=exam.randomize_options,
        status=exam.status,
        results_released=exam.results_released,
        grading_scale=normalize_scale(exam.grading_scale),
        course=exam.course,
        available_questions=available,
        attempt_count=attempt_count,
    )


def attempt_to_row(db: Session, attempt: ExaminationAttempt) -> AttemptMonitorRow:
    student = attempt.student
    candidate = attempt.candidate
    profile = student.student_profile if student else None
    result = attempt.result
    violations = (
        db.scalar(
            select(func.count(ExaminationViolation.id)).where(
                ExaminationViolation.attempt_id == attempt.id
            )
        )
        or 0
    )
    now = utcnow()
    return AttemptMonitorRow(
        attempt_id=attempt.id,
        student_id=candidate.id if candidate else attempt.student_id,
        student_name=candidate.full_name if candidate else (student.full_name if student else "Unknown student"),
        registration_number=candidate.registration_number if candidate else (student.registration_number if student else None),
        programme=profile.programme if profile else None,
        status=attempt.status,
        started_at=ensure_utc(attempt.started_at),
        deadline_at=ensure_utc(attempt.deadline_at),
        submitted_at=ensure_utc(attempt.submitted_at) if attempt.submitted_at else None,
        seconds_remaining=(
            seconds_remaining(attempt.deadline_at, now)
            if attempt.status == "in_progress"
            else 0
        ),
        score=result.score if result else None,
        total_marks=result.total_marks if result else None,
        percentage=result.percentage if result else None,
        grade=result.grade if result else None,
        violation_count=violations,
        last_seen_at=(
            ensure_utc(attempt.last_saved_at) if attempt.last_saved_at else None
        ),
    )


def available_question_count(db: Session, exam: Examination) -> int:
    return (
        db.scalar(
            select(func.count(Question.id)).where(
                Question.course_id == exam.course_id, Question.is_active.is_(True)
            )
        )
        or 0
    )
