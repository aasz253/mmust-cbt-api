from __future__ import annotations

import hashlib
import random
import secrets
import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.security import utcnow
from app.models import (
    AttemptStatus,
    Examination,
    ExaminationAttempt,
    ExaminationResult,
    ExaminationSession,
    Question,
    QuestionOption,
    StudentAnswer,
    User,
)
from app.schemas.exam import (
    AnswerState,
    AttemptState,
    OptionPublic,
    QuestionPublic,
)
from app.utils.time import ensure_utc, seconds_remaining

OPTION_LABELS = "ABCDEFGH"


def build_option_order(question: Question, randomize: bool) -> list[str]:
    options = sorted(question.options, key=lambda option: option.label)
    if randomize:
        options = options[:]
        random.shuffle(options)
    return [str(option.id) for option in options]


def create_attempt(
    db: Session,
    *,
    examination: Examination,
    student: Optional[User],
    request_user_agent: Optional[str],
    ip_address: Optional[str],
    candidate_full_name: Optional[str] = None,
    candidate_registration_number: Optional[str] = None,
) -> ExaminationAttempt:
    questions = db.scalars(
        select(Question)
        .where(
            Question.course_id == examination.course_id,
            Question.created_by == examination.created_by,
            Question.is_active.is_(True),
        )
        .options(selectinload(Question.options))
    ).unique().all()
    if len(questions) < examination.question_count:
        raise ValueError(
            f"This examination requires {examination.question_count} active questions, "
            f"but only {len(questions)} are available."
        )
    if examination.randomize_questions:
        selected = random.sample(questions, examination.question_count)
    else:
        selected = questions[: examination.question_count]
        selected.sort(key=lambda question: ensure_utc(question.created_at))

    now = utcnow()
    deadline = ensure_utc(examination.closes_at)
    attempt_deadline = min(now.timestamp() + examination.duration_minutes * 60, deadline.timestamp())
    deadline_at = datetime.fromtimestamp(attempt_deadline, tz=now.tzinfo)

    option_order = {
        str(question.id): build_option_order(question, examination.randomize_options)
        for question in selected
    }
    attempt = ExaminationAttempt(
        examination_id=examination.id,
        student_id=student.id if student is not None else None,
        status=AttemptStatus.IN_PROGRESS.value,
        started_at=now,
        deadline_at=deadline_at,
        question_order=[str(question.id) for question in selected],
        option_order=option_order,
        current_question_index=0,
        candidate_full_name=candidate_full_name,
        candidate_registration_number=candidate_registration_number,
    )
    db.add(attempt)
    db.flush()

    token = secrets.token_urlsafe(32)
    db.add(
        ExaminationSession(
            attempt_id=attempt.id,
            session_token_hash=hashlib.sha256(token.encode()).hexdigest(),
            user_agent=request_user_agent[:500] if request_user_agent else None,
            ip_address=ip_address,
            created_at=now,
            last_seen_at=now,
        )
    )
    return attempt


def build_attempt_state(
    db: Session, attempt: ExaminationAttempt, token: Optional[str] = None
) -> AttemptState:
    attempt = (
        db.scalar(
            select(ExaminationAttempt)
            .where(ExaminationAttempt.id == attempt.id)
            .options(selectinload(ExaminationAttempt.answers), selectinload(ExaminationAttempt.candidate))
        )
        or attempt
    )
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
    answer_states: list[AnswerState] = []
    public_questions: list[QuestionPublic] = []
    answered_count = 0
    flagged_count = 0

    for index, question_id in enumerate(question_ids, start=1):
        question = questions.get(question_id)
        if question is None:
            continue
        option_ids = attempt.option_order.get(str(question_id), [])
        options_by_id = {str(option.id): option for option in question.options}
        ordered_options = [
            options_by_id[option_id] for option_id in option_ids if option_id in options_by_id
        ]
        if not ordered_options:
            ordered_options = sorted(question.options, key=lambda option: option.label)
        displayed_options = [
            OptionPublic(
                id=option.id,
                label=OPTION_LABELS[position] if position < len(OPTION_LABELS) else str(position + 1),
                text=option.option_text,
            )
            for position, option in enumerate(ordered_options)
        ]
        public_questions.append(
            QuestionPublic(
                id=question.id,
                number=index,
                topic=question.topic,
                question_text=question.question_text,
                question_type=question.question_type,
                marks=question.marks,
                options=displayed_options,
            )
        )
        answer = answers.get(question_id)
        selected_option_id = answer.selected_option_id if answer else None
        is_flagged = answer.is_flagged if answer else False
        if selected_option_id:
            answered_count += 1
        if is_flagged:
            flagged_count += 1
        answer_states.append(
            AnswerState(
                question_id=question_id,
                selected_option_id=selected_option_id,
                is_flagged=is_flagged,
            )
        )

    now = utcnow()
    return AttemptState(
        attempt_id=attempt.id,
        examination_id=attempt.examination_id,
        status=attempt.status,
        started_at=ensure_utc(attempt.started_at),
        deadline_at=ensure_utc(attempt.deadline_at),
        server_time=now,
        seconds_remaining=seconds_remaining(attempt.deadline_at, now),
        current_question_index=attempt.current_question_index,
        questions=public_questions,
        answers=answer_states,
        total_questions=len(public_questions),
        answered_count=answered_count,
        flagged_count=flagged_count,
        token=token,
        candidate_full_name=attempt.candidate.full_name if attempt.candidate else None,
        candidate_registration_number=attempt.candidate.registration_number if attempt.candidate else None,
    )


def get_result(db: Session, attempt_id: uuid.UUID) -> Optional[ExaminationResult]:
    return db.scalar(
        select(ExaminationResult).where(ExaminationResult.attempt_id == attempt_id)
    )


def violation_count(db: Session, attempt_id: uuid.UUID) -> int:
    from app.models import ExaminationViolation

    return (
        db.scalar(
            select(func.count(ExaminationViolation.id)).where(
                ExaminationViolation.attempt_id == attempt_id
            )
        )
        or 0
    )
