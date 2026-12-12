from __future__ import annotations

import threading
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_client_ip, get_current_user, require_attempt, require_student
from app.core.database import get_db
from app.core.security import create_attempt_token, utcnow, verify_password
from app.models import (
    AttemptStatus,
    CandidatePin,
    Examination,
    ExaminationAttempt,
    StudentAnswer,
    User,
)
from app.schemas.exam import (
    AnswerSaveRequest,
    AnswerSaveResponse,
    AttemptState,
    CandidateStartByPinRequest,
    CandidateStartRequest,
    ExamDetail,
    ExamSummary,
    HeartbeatRequest,
    HeartbeatResponse,
    SubmitRequest,
    SubmitResponse,
)
from app.services.exam_delivery import build_attempt_state, create_attempt, get_result
from app.services.exam_results import finalize_expired_attempts, mark_attempt
from app.services.serializers import (
    build_exam_detail,
    build_exam_summary,
    build_result_public,
    get_attempt_for_student,
)
from app.utils.time import ensure_utc, seconds_remaining

router = APIRouter(prefix="/examinations", tags=["Examinations"])


# Cap concurrent PIN verifications: argon2 is CPU/memory heavy and a burst
# of simultaneous starts must never OOM a small free-tier instance.
_PIN_VERIFY_SEMAPHORE = threading.BoundedSemaphore(4)


def _verify_pin(supplied_pin: str, pin_hash: str) -> bool:
    with _PIN_VERIFY_SEMAPHORE:
        return verify_password(supplied_pin, pin_hash)


def _load_exam(db: Session, exam_id: uuid.UUID) -> Examination:
    exam = db.scalar(
        select(Examination)
        .where(Examination.id == exam_id)
        .options(
            selectinload(Examination.course),
            selectinload(Examination.creator).selectinload(User.lecturer_profile),
        )
    )
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Examination not found")
    return exam


def _load_exam_light(db: Session, exam_id: uuid.UUID) -> Examination:
    """Load only the examination row (no course/creator eager loads).

    Used on hot candidate paths (heartbeat/answer/submit) so hundreds of
    concurrent students cost one indexed lookup instead of a join chain.
    """
    exam = db.get(Examination, exam_id)
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Examination not found")
    return exam


def _load_owned_attempt(
    db: Session,
    exam_id: uuid.UUID,
    student: User,
    *,
    lock: bool = False,
) -> ExaminationAttempt:
    query = select(ExaminationAttempt).where(
        ExaminationAttempt.examination_id == exam_id,
        ExaminationAttempt.student_id == student.id,
    )
    if lock:
        query = query.with_for_update()
    attempt = db.scalar(query)
    if attempt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No examination attempt was found for this student",
        )
    if attempt.student_id != student.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Access denied")
    return attempt


def _expire_if_needed(db: Session, attempt: ExaminationAttempt, exam: Examination) -> None:
    if attempt.status != AttemptStatus.IN_PROGRESS.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This examination attempt has already been submitted",
        )
    if ensure_utc(attempt.deadline_at) <= utcnow():
        mark_attempt(db, attempt, timed_out=True)
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Examination time has expired. Your saved answers were submitted automatically.",
        )


@router.get("/candidate", response_model=list[ExamSummary])
def list_candidate_examinations(db: Session = Depends(get_db)) -> list[ExamSummary]:
    exams = db.scalars(
        select(Examination)
        .where(Examination.status == "published")
        .options(selectinload(Examination.course))
        .order_by(Examination.starts_at.desc())
    ).all()
    now = utcnow()
    return [
        build_exam_summary(exam, None)
        for exam in exams
        if exam.starts_at <= now <= exam.closes_at
    ]


@router.post("/{exam_id}/candidate/start", response_model=AttemptState)
def candidate_start(
    exam_id: uuid.UUID,
    payload: CandidateStartRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AttemptState:
    exam = _load_exam(db, exam_id)
    return _start_candidate_attempt(
        db, exam, payload.full_name, payload.registration_number, payload.pin, request
    )


@router.post("/candidate/start-by-pin", response_model=AttemptState)
def candidate_start_by_pin(
    payload: CandidateStartByPinRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AttemptState:
    """Start by exam PIN alone: the shared PIN identifies which open
    examination (course unit) the candidate belongs to, so the candidate
    never has to select a course/exam in the UI."""
    supplied_pin = (payload.pin or "").strip()
    if not supplied_pin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid exam PIN. Use the PIN given by your lecturer for your course unit.",
        )
    now = utcnow()
    published = db.scalars(
        select(Examination).where(Examination.status == "published")
    ).all()
    matched = None
    for exam in published:
        if (
            ensure_utc(exam.starts_at) <= now <= ensure_utc(exam.closes_at)
            and exam.exam_pin_hash
            and _verify_pin(supplied_pin, exam.exam_pin_hash)
        ):
            matched = exam
            break
    if matched is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid exam PIN. Use the PIN given by your lecturer for your course unit.",
        )
    return _start_candidate_attempt(
        db,
        matched,
        payload.full_name,
        payload.registration_number,
        supplied_pin,
        request,
        pin_already_verified=True,
    )


def _start_candidate_attempt(
    db: Session,
    exam: Examination,
    full_name_raw: str,
    registration_raw: str,
    pin: Optional[str],
    request: Request,
    *,
    pin_already_verified: bool = False,
) -> AttemptState:
    exam_id = exam.id
    now = utcnow()
    if exam.status != "published":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This examination is not open for candidates")
    if now < ensure_utc(exam.starts_at):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"This examination opens at {ensure_utc(exam.starts_at).isoformat()}")
    if now >= ensure_utc(exam.closes_at):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This examination has closed")

    registration_number = registration_raw.strip().upper()
    full_name = full_name_raw.strip()

    # When the lecturer has issued candidate PINs for this examination, the
    # candidate must present the PIN issued for their registration number
    # (also required to resume an in-progress attempt). Examinations with
    # no PINs configured keep the name + registration-number flow.
    pins_configured = (
        None
        if pin_already_verified
        else db.scalar(
            select(CandidatePin.id).where(CandidatePin.examination_id == exam_id).limit(1)
        )
    )
    if pins_configured is not None:
        pin_row = db.scalar(
            select(CandidatePin).where(
                CandidatePin.examination_id == exam_id,
                CandidatePin.registration_number == registration_number,
            )
        )
        supplied_pin = (pin or "").strip()
        if (
            pin_row is None
            or not supplied_pin
            or not _verify_pin(supplied_pin, pin_row.pin_hash)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Invalid registration number or exam PIN. Use the PIN issued "
                    "by your lecturer for this examination."
                ),
            )
    elif exam.exam_pin_hash and not pin_already_verified:
        # Whole-exam PIN: one lecturer-issued PIN for every candidate.
        supplied_pin = (pin or "").strip()
        if not supplied_pin or not _verify_pin(supplied_pin, exam.exam_pin_hash):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Invalid exam PIN. Use the PIN given by your lecturer for "
                    "this examination."
                ),
            )

    existing = db.scalar(
        select(ExaminationAttempt).where(
            ExaminationAttempt.examination_id == exam_id,
            ExaminationAttempt.candidate_registration_number == registration_number,
        )
    )
    if existing is not None:
        if existing.status == AttemptStatus.IN_PROGRESS.value:
            _expire_if_needed(db, existing, exam)
            token = create_attempt_token(
                existing.id,
                timedelta(seconds=max(1, int((ensure_utc(existing.deadline_at) - now).total_seconds()))),
            )
            return build_attempt_state(db, existing, token=token)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already attempted this examination. Only one attempt is permitted.",
        )

    attempt = create_attempt(
        db,
        examination=exam,
        student=None,
        candidate_full_name=full_name,
        candidate_registration_number=registration_number,
        request_user_agent=request.headers.get("user-agent"),
        ip_address=get_client_ip(request),
    )
    token = create_attempt_token(
        attempt.id,
        timedelta(minutes=max(1, exam.duration_minutes + 5)),
    )
    state = build_attempt_state(db, attempt, token=token)
    db.commit()
    return state


@router.get("/{exam_id}/candidate/attempt", response_model=AttemptState)
def candidate_attempt(
    exam_id: uuid.UUID,
    db: Session = Depends(get_db),
    attempt: ExaminationAttempt = Depends(require_attempt),
) -> AttemptState:
    exam = _load_exam_light(db, exam_id)
    _expire_if_needed(db, attempt, exam)
    token = create_attempt_token(
        attempt.id,
        timedelta(seconds=max(1, int((ensure_utc(attempt.deadline_at) - utcnow()).total_seconds()))),
    )
    return build_attempt_state(db, attempt, token=token)


@router.get("/{exam_id}/candidate/exam", response_model=ExamDetail)
def candidate_exam(
    exam_id: uuid.UUID,
    db: Session = Depends(get_db),
    attempt: ExaminationAttempt = Depends(require_attempt),
) -> ExamDetail:
    exam = _load_exam(db, exam_id)
    return build_exam_detail(exam, attempt, include_own_score=True)


@router.get("/{exam_id}", response_model=ExamDetail)
def get_examination(
    exam_id: uuid.UUID,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> ExamDetail:
    finalize_expired_attempts(db, examination_id=exam_id)
    exam = _load_exam(db, exam_id)
    if exam.status == "draft":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Examination not found")
    attempt = get_attempt_for_student(db, exam_id, student)
    return build_exam_detail(exam, attempt)


@router.post("/{exam_id}/start", response_model=AttemptState)
def start_examination(
    exam_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> AttemptState:
    exam = _load_exam(db, exam_id)
    now = utcnow()
    if exam.status != "published":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This examination is not open for candidates",
        )
    if now < ensure_utc(exam.starts_at):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This examination opens at {ensure_utc(exam.starts_at).isoformat()}",
        )
    if now >= ensure_utc(exam.closes_at):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This examination has closed",
        )

    existing = db.scalar(
        select(ExaminationAttempt).where(
            ExaminationAttempt.examination_id == exam_id,
            ExaminationAttempt.student_id == student.id,
        )
    )
    if existing is not None:
        if existing.status == AttemptStatus.IN_PROGRESS.value:
            _expire_if_needed(db, existing, exam)
            return build_attempt_state(db, existing)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already attempted this examination. Only one attempt is permitted.",
        )

    try:
        attempt = create_attempt(
            db,
            examination=exam,
            student=student,
            request_user_agent=request.headers.get("user-agent"),
            ip_address=get_client_ip(request),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(ExaminationAttempt).where(
                ExaminationAttempt.examination_id == exam_id,
                ExaminationAttempt.student_id == student.id,
            )
        )
        if existing and existing.status == AttemptStatus.IN_PROGRESS.value:
            return build_attempt_state(db, existing)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An attempt already exists for this examination",
        )
    return build_attempt_state(db, attempt)


@router.get("/{exam_id}/attempt", response_model=AttemptState)
def recover_attempt(
    exam_id: uuid.UUID,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> AttemptState:
    attempt = _load_owned_attempt(db, exam_id, student)
    _expire_if_needed(db, attempt, _load_exam(db, exam_id))
    return build_attempt_state(db, attempt)


@router.post("/{exam_id}/candidate/answer", response_model=AnswerSaveResponse)
def candidate_answer(
    exam_id: uuid.UUID,
    payload: AnswerSaveRequest,
    db: Session = Depends(get_db),
    attempt: ExaminationAttempt = Depends(require_attempt),
) -> AnswerSaveResponse:
    exam = _load_exam_light(db, exam_id)
    _expire_if_needed(db, attempt, exam)

    valid_question_ids = {uuid.UUID(question_id) for question_id in attempt.question_order}
    if payload.question_id not in valid_question_ids:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Question does not belong to this examination attempt")

    from app.models import QuestionOption

    answer = db.scalar(
        select(StudentAnswer).where(
            StudentAnswer.attempt_id == attempt.id,
            StudentAnswer.question_id == payload.question_id,
        )
    )
    if payload.selected_option_id is not None:
        option = db.get(QuestionOption, payload.selected_option_id)
        if option is None or option.question_id != payload.question_id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Selected option does not belong to this question")
    if answer is None:
        answer = StudentAnswer(attempt_id=attempt.id, question_id=payload.question_id)
        db.add(answer)
    if payload.selected_option_id is not None:
        answer.selected_option_id = payload.selected_option_id
        answer.answered_at = utcnow()
    if payload.is_flagged is not None:
        answer.is_flagged = payload.is_flagged
    if payload.current_question_index is not None:
        attempt.current_question_index = min(
            payload.current_question_index, max(0, len(attempt.question_order) - 1)
        )
    attempt.last_saved_at = utcnow()
    db.commit()

    counts = db.scalars(select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id)).all()
    return AnswerSaveResponse(
        saved=True,
        answered_count=sum(1 for item in counts if item.selected_option_id),
        flagged_count=sum(1 for item in counts if item.is_flagged),
        saved_at=utcnow(),
        seconds_remaining=seconds_remaining(attempt.deadline_at),
    )


@router.post("/{exam_id}/answer", response_model=AnswerSaveResponse)
def save_answer(
    exam_id: uuid.UUID,
    payload: AnswerSaveRequest,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> AnswerSaveResponse:
    exam = _load_exam(db, exam_id)
    attempt = _load_owned_attempt(db, exam_id, student, lock=True)
    _expire_if_needed(db, attempt, exam)

    valid_question_ids = {uuid.UUID(question_id) for question_id in attempt.question_order}
    if payload.question_id not in valid_question_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Question does not belong to this examination attempt",
        )

    answer = db.scalar(
        select(StudentAnswer).where(
            StudentAnswer.attempt_id == attempt.id,
            StudentAnswer.question_id == payload.question_id,
        )
    )
    if payload.selected_option_id is not None:
        from app.models import QuestionOption

        option = db.get(QuestionOption, payload.selected_option_id)
        if option is None or option.question_id != payload.question_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Selected option does not belong to this question",
            )
    if answer is None:
        answer = StudentAnswer(
            attempt_id=attempt.id,
            question_id=payload.question_id,
        )
        db.add(answer)
    if payload.selected_option_id is not None:
        answer.selected_option_id = payload.selected_option_id
        answer.answered_at = utcnow()
    if payload.is_flagged is not None:
        answer.is_flagged = payload.is_flagged
    if payload.current_question_index is not None:
        attempt.current_question_index = min(
            payload.current_question_index, max(0, len(attempt.question_order) - 1)
        )
    attempt.last_saved_at = utcnow()
    db.commit()

    counts = db.scalars(
        select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id)
    ).all()
    return AnswerSaveResponse(
        saved=True,
        answered_count=sum(1 for item in counts if item.selected_option_id),
        flagged_count=sum(1 for item in counts if item.is_flagged),
        saved_at=utcnow(),
        seconds_remaining=seconds_remaining(attempt.deadline_at),
    )


@router.post("/{exam_id}/candidate/heartbeat", response_model=HeartbeatResponse)
def candidate_heartbeat(
    exam_id: uuid.UUID,
    payload: HeartbeatRequest,
    db: Session = Depends(get_db),
    attempt: ExaminationAttempt = Depends(require_attempt),
) -> HeartbeatResponse:
    exam = _load_exam_light(db, exam_id)
    if attempt.status != AttemptStatus.IN_PROGRESS.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt already submitted")
    if ensure_utc(attempt.deadline_at) <= utcnow():
        _expire_if_needed(db, attempt, exam)
    if payload.current_question_index is not None:
        attempt.current_question_index = min(
            payload.current_question_index, max(0, len(attempt.question_order) - 1)
        )
    attempt.last_saved_at = utcnow()
    for session in attempt.sessions:
        if session.ended_at is None:
            session.last_seen_at = utcnow()
    counts = db.scalars(select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id)).all()
    db.commit()
    return HeartbeatResponse(
        server_time=utcnow(),
        seconds_remaining=seconds_remaining(attempt.deadline_at),
        status=attempt.status,
        answered_count=sum(1 for item in counts if item.selected_option_id),
    )


@router.post("/{exam_id}/heartbeat", response_model=HeartbeatResponse)
def heartbeat(
    exam_id: uuid.UUID,
    payload: HeartbeatRequest,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> HeartbeatResponse:
    attempt = _load_owned_attempt(db, exam_id, student)
    if attempt.status != AttemptStatus.IN_PROGRESS.value:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Attempt already submitted")
    if ensure_utc(attempt.deadline_at) <= utcnow():
        _expire_if_needed(db, attempt, _load_exam(db, exam_id))
    if payload.current_question_index is not None:
        attempt.current_question_index = min(
            payload.current_question_index, max(0, len(attempt.question_order) - 1)
        )
    attempt.last_saved_at = utcnow()
    for session in attempt.sessions:
        if session.ended_at is None:
            session.last_seen_at = utcnow()
    counts = db.scalars(
        select(StudentAnswer).where(StudentAnswer.attempt_id == attempt.id)
    ).all()
    db.commit()
    return HeartbeatResponse(
        server_time=utcnow(),
        seconds_remaining=seconds_remaining(attempt.deadline_at),
        status=attempt.status,
        answered_count=sum(1 for item in counts if item.selected_option_id),
    )


@router.post("/{exam_id}/candidate/submit", response_model=SubmitResponse)
def candidate_submit(
    exam_id: uuid.UUID,
    payload: SubmitRequest,
    request: Request,
    db: Session = Depends(get_db),
    attempt: ExaminationAttempt = Depends(require_attempt),
) -> SubmitResponse:
    if not payload.confirm:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Submission confirmation is required")
    exam = _load_exam_light(db, exam_id)

    if attempt.status != AttemptStatus.IN_PROGRESS.value:
        result = get_result(db, attempt.id)
        return SubmitResponse(
            submitted=True,
            attempt_id=attempt.id,
            submitted_at=ensure_utc(attempt.submitted_at or utcnow()),
            already_submitted=True,
            result_visible=bool(result),
            result=build_result_public(db, exam, attempt, result) if result else None,
            message="This examination was already submitted. Your score is shown on this page.",
        )

    timed_out = ensure_utc(attempt.deadline_at) <= utcnow()
    result = mark_attempt(db, attempt, timed_out=timed_out)
    db.commit()

    return SubmitResponse(
        submitted=True,
        attempt_id=attempt.id,
        submitted_at=ensure_utc(result.submitted_at),
        already_submitted=False,
        result_visible=True,
        result=build_result_public(db, exam, attempt, result),
        message="Examination submitted and marked. Your score is shown on this page.",
    )


@router.post("/{exam_id}/submit", response_model=SubmitResponse)
def submit_examination(
    exam_id: uuid.UUID,
    payload: SubmitRequest,
    request: Request,
    db: Session = Depends(get_db),
    student: User = Depends(require_student),
) -> SubmitResponse:
    if not payload.confirm:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Submission confirmation is required",
        )
    exam = _load_exam(db, exam_id)
    attempt = _load_owned_attempt(db, exam_id, student, lock=True)

    if attempt.status != AttemptStatus.IN_PROGRESS.value:
        result = get_result(db, attempt.id)
        return SubmitResponse(
            submitted=True,
            attempt_id=attempt.id,
            submitted_at=ensure_utc(attempt.submitted_at or utcnow()),
            already_submitted=True,
            result_visible=bool(exam.results_released and result),
            result=build_result_public(db, exam, attempt, result)
            if result and exam.results_released
            else None,
            message="This examination was already submitted.",
        )

    timed_out = ensure_utc(attempt.deadline_at) <= utcnow()
    result = mark_attempt(db, attempt, timed_out=timed_out)
    db.commit()

    return SubmitResponse(
        submitted=True,
        attempt_id=attempt.id,
        submitted_at=ensure_utc(result.submitted_at),
        already_submitted=False,
        result_visible=bool(exam.results_released),
        result=build_result_public(db, exam, attempt, result)
        if exam.results_released
        else None,
        message=(
            "Examination submitted and marked. Results are available."
            if exam.results_released
            else "Examination submitted successfully. Your results will be released by the lecturer."
        ),
    )
