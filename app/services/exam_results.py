from __future__ import annotations

import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.security import utcnow
from app.models import (
    AttemptStatus,
    Examination,
    ExaminationAttempt,
    ExaminationResult,
    ExaminationViolation,
    Question,
    StudentAnswer,
)
from app.services.grading import grade_for_percentage
from app.utils.time import ensure_utc


def mark_attempt(
    db: Session,
    attempt: ExaminationAttempt,
    *,
    timed_out: bool = False,
    now: datetime | None = None,
) -> ExaminationResult:
    """Mark an attempt inside the caller's transaction.

    Only the backend decides correctness, totals and submission state.
    """
    now = ensure_utc(now or utcnow())
    exam = db.get(Examination, attempt.examination_id)
    if exam is None:
        raise ValueError("Examination not found")

    question_ids = [uuid.UUID(qid) for qid in attempt.question_order]
    questions = {
        question.id: question
        for question in db.scalars(
            select(Question)
            .where(Question.id.in_(question_ids))
            .options(selectinload(Question.options))
        ).all()
    }
    answers = {
        answer.question_id: answer
        for answer in db.scalars(
            select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id)
        ).all()
    }

    score = 0
    for question_id in question_ids:
        question = questions.get(question_id)
        answer = answers.get(question_id)
        if question is None or answer is None or answer.selected_option_id is None:
            continue
        selected = next(
            (option for option in question.options if option.id == answer.selected_option_id), None
        )
        if selected is not None and selected.is_correct:
            score += question.marks

    total_marks = sum(question.marks for question in questions.values()) if questions else 0
    percentage = round((score / total_marks) * 100, 2) if total_marks else 0.0
    grade = grade_for_percentage(percentage, exam.grading_scale)
    passed = percentage >= exam.pass_mark_percentage
    submitted_at = ensure_utc(attempt.submitted_at) if attempt.submitted_at else now
    started_at = ensure_utc(attempt.started_at)
    time_spent = max(0, int((submitted_at - started_at).total_seconds()))
    if attempt.deadline_at:
        max_time = int((ensure_utc(attempt.deadline_at) - started_at).total_seconds())
        time_spent = min(time_spent, max(0, max_time))

    attempt.status = (
        AttemptStatus.TIMED_OUT.value if timed_out else AttemptStatus.SUBMITTED.value
    )
    attempt.submitted_at = submitted_at
    attempt.time_spent_seconds = time_spent

    result = db.scalar(
        select(ExaminationResult).where(ExaminationResult.attempt_id == attempt.id)
    )
    if result is None:
        result = ExaminationResult(attempt_id=attempt.id)
        db.add(result)

    result.score = score
    result.total_marks = total_marks
    result.percentage = percentage
    result.grade = grade
    result.passed = passed
    result.submitted_at = submitted_at
    result.time_spent_seconds = time_spent
    result.calculated_at = now

    for session in attempt.sessions:
        if session.ended_at is None:
            session.ended_at = now

    # Detection for direct-API attempts that never ran the exam page: the
    # web UI heartbeats every 20s (updating session.last_seen_at). A long
    # attempt whose session was never heartbeated is flagged for review.
    if (now - started_at).total_seconds() > 90 and attempt.sessions:
        heartbeated = any(
            ensure_utc(session.last_seen_at)
            > ensure_utc(session.created_at) + timedelta(seconds=5)
            for session in attempt.sessions
        )
        if not heartbeated:
            db.add(
                ExaminationViolation(
                    attempt_id=attempt.id,
                    examination_id=attempt.examination_id,
                    student_id=attempt.student_id,
                    violation_type="SUSPICIOUS_ACTIVITY",
                    severity="medium",
                    occurred_at=now,
                    details={
                        "message": (
                            "No exam-page heartbeat telemetry was received for this "
                            "attempt (possible direct-API access without the "
                            "fullscreen/camera exam page)."
                        )
                    },
                    review_status="pending",
                )
            )

    return result


def finalize_expired_attempts(
    db: Session, *, examination_id: uuid.UUID | None = None
) -> int:
    """Lazily finalize attempts whose server deadline has passed.

    This is idempotent and is called by student and lecturer read endpoints, so
    the server remains authoritative without relying on the browser.
    """
    now = utcnow()
    query = select(ExaminationAttempt).where(
        ExaminationAttempt.status == AttemptStatus.IN_PROGRESS.value,
        ExaminationAttempt.deadline_at <= now,
    )
    if examination_id:
        query = query.where(ExaminationAttempt.examination_id == examination_id)
    attempts = db.scalars(query).unique().all()
    if not attempts:
        return 0
    for attempt in attempts:
        mark_attempt(db, attempt, timed_out=True, now=now)
    db.commit()
    return len(attempts)
