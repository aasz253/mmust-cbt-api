from __future__ import annotations

import secrets
import uuid
from typing import Optional

from pydantic import BaseModel, Field

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_lecturer
from app.core.database import get_db
from app.core.security import hash_password, utcnow
from app.models import (
    AttemptStatus,
    CandidatePin,
    Course,
    Examination,
    ExaminationAttempt,
    ExaminationResult,
    Question,
    User,
)
from app.schemas.lecturer import (
    ExamCreate,
    ExamListResponse,
    ExamUpdate,
    LecturerExamOut,
)
from app.schemas.lecturer_extra import ReleaseResultsResponse
from app.services.audit import write_audit
from app.services.exam_results import finalize_expired_attempts, mark_attempt
from app.services.grading import grade_for_percentage, normalize_scale
from app.services.lecturer_views import available_question_count, exam_to_out
from app.services.settings import get_examination_defaults
from app.services.export_submissions import export_exam_submissions_as_doc, generate_submission_download_response
from app.utils.time import ensure_utc

router = APIRouter(prefix="/lecturer/examinations", tags=["Examination management"])


def _load_exam(db: Session, exam_id: uuid.UUID) -> Examination:
    exam = db.scalar(
        select(Examination)
        .where(Examination.id == exam_id)
        .options(selectinload(Examination.course))
    )
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Examination not found")
    return exam


def _attempt_count(db: Session, exam_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count(ExaminationAttempt.id)).where(
                ExaminationAttempt.examination_id == exam_id
            )
        )
        or 0
    )


@router.get("", response_model=ExamListResponse)
def list_examinations(
    db: Session = Depends(get_db), _lecturer: User = Depends(require_lecturer)
) -> ExamListResponse:
    finalize_expired_attempts(db)
    exams = db.scalars(
        select(Examination)
        .options(selectinload(Examination.course))
        .order_by(Examination.created_at.desc())
    ).all()
    return ExamListResponse(
        examinations=[exam_to_out(db, exam) for exam in exams], total=len(exams)
    )


@router.get("/{exam_id}", response_model=LecturerExamOut)
def get_examination(
    exam_id: uuid.UUID,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> LecturerExamOut:
    return exam_to_out(db, _load_exam(db, exam_id))


@router.post("", response_model=LecturerExamOut, status_code=status.HTTP_201_CREATED)
def create_examination(
    payload: ExamCreate,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> LecturerExamOut:
    course = db.get(Course, payload.course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found")
    defaults = get_examination_defaults(db)
    grading_scale = (
        [band.model_dump() for band in payload.grading_scale]
        if payload.grading_scale
        else defaults["grading_scale"]
    )
    exam = Examination(
        course_id=payload.course_id,
        created_by=lecturer.id,
        title=payload.title.strip(),
        academic_year=payload.academic_year,
        semester=payload.semester,
        instructions=payload.instructions.strip(),
        duration_minutes=payload.duration_minutes,
        starts_at=ensure_utc(payload.starts_at),
        closes_at=ensure_utc(payload.closes_at),
        question_count=payload.question_count,
        marks_per_question=payload.marks_per_question,
        pass_mark_percentage=payload.pass_mark_percentage,
        randomize_questions=payload.randomize_questions,
        randomize_options=payload.randomize_options,
        grading_scale=normalize_scale(grading_scale),
        status="draft",
        results_released=False,
    )
    db.add(exam)
    db.flush()
    write_audit(
        db,
        actor_id=lecturer.id,
        action="EXAMINATION_CREATED",
        entity_type="examination",
        entity_id=str(exam.id),
        details={"title": exam.title},
        request=request,
    )
    db.commit()
    db.refresh(exam)
    return exam_to_out(db, exam)


@router.put("/{exam_id}", response_model=LecturerExamOut)
def update_examination(
    exam_id: uuid.UUID,
    payload: ExamUpdate,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> LecturerExamOut:
    exam = _load_exam(db, exam_id)
    data = payload.model_dump(exclude_unset=True)
    attempt_count = _attempt_count(db, exam_id)
    if attempt_count:
        for field in ["question_count", "marks_per_question"]:
            if field in data and data[field] != getattr(exam, field):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Question count and marks per question cannot change after candidates "
                        "have started the examination."
                    ),
                )
    if "grading_scale" in data and data["grading_scale"] is not None:
        data["grading_scale"] = normalize_scale(data["grading_scale"])
    if "starts_at" in data and data["starts_at"] is not None:
        data["starts_at"] = ensure_utc(data["starts_at"])
    if "closes_at" in data and data["closes_at"] is not None:
        data["closes_at"] = ensure_utc(data["closes_at"])
    new_start = data.get("starts_at", ensure_utc(exam.starts_at))
    new_close = data.get("closes_at", ensure_utc(exam.closes_at))
    if new_close <= new_start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Closing time must be after the start time",
        )
    for field, value in data.items():
        setattr(exam, field, value)
    if "closes_at" in data:
        # Bring active attempts forward if the lecturer shortens the window.
        attempts = db.scalars(
            select(ExaminationAttempt).where(
                ExaminationAttempt.examination_id == exam.id,
                ExaminationAttempt.status == AttemptStatus.IN_PROGRESS.value,
            )
        ).all()
        for attempt in attempts:
            if ensure_utc(attempt.deadline_at) > ensure_utc(exam.closes_at):
                attempt.deadline_at = ensure_utc(exam.closes_at)
    write_audit(
        db,
        actor_id=lecturer.id,
        action="EXAMINATION_UPDATED",
        entity_type="examination",
        entity_id=str(exam.id),
        details={"fields": sorted(data.keys())},
        request=request,
    )
    db.commit()
    db.refresh(exam)
    return exam_to_out(db, exam)


@router.post("/{exam_id}/publish", response_model=LecturerExamOut)
def publish_examination(
    exam_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> LecturerExamOut:
    exam = _load_exam(db, exam_id)
    available = available_question_count(db, exam)
    if available < exam.question_count:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"The question bank has {available} active questions but this examination "
                f"requires {exam.question_count}. Add more questions before publishing."
            ),
        )
    if ensure_utc(exam.closes_at) <= utcnow():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="The closing time has already passed"
        )
    was_closed = exam.status == "closed"
    exam.status = "published"
    exam.published_at = utcnow()
    exam.closed_at = None
    # A reopened examination must not immediately expose previously released results
    # to a new cohort of candidates.
    if was_closed:
        exam.results_released = False
    write_audit(
        db,
        actor_id=lecturer.id,
        action="EXAMINATION_PUBLISHED",
        entity_type="examination",
        entity_id=str(exam.id),
        request=request,
    )
    db.commit()
    db.refresh(exam)
    return exam_to_out(db, exam)


@router.post("/{exam_id}/close", response_model=LecturerExamOut)
def close_examination(
    exam_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> LecturerExamOut:
    exam = _load_exam(db, exam_id)
    attempts = db.scalars(
        select(ExaminationAttempt).where(
            ExaminationAttempt.examination_id == exam.id,
            ExaminationAttempt.status == AttemptStatus.IN_PROGRESS.value,
        )
    ).all()
    for attempt in attempts:
        mark_attempt(db, attempt, timed_out=True)
    exam.status = "closed"
    exam.closed_at = utcnow()
    write_audit(
        db,
        actor_id=lecturer.id,
        action="EXAMINATION_CLOSED",
        entity_type="examination",
        entity_id=str(exam.id),
        details={"auto_submitted_attempts": len(attempts)},
        request=request,
    )
    db.commit()
    db.refresh(exam)
    return exam_to_out(db, exam)


@router.post("/{exam_id}/release-results", response_model=ReleaseResultsResponse)
def release_results(
    exam_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> ReleaseResultsResponse:
    exam = _load_exam(db, exam_id)
    if exam.status == "draft":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Publish and run the examination before releasing results",
        )
    in_progress = (
        db.scalar(
            select(func.count(ExaminationAttempt.id)).where(
                ExaminationAttempt.examination_id == exam.id,
                ExaminationAttempt.status == AttemptStatus.IN_PROGRESS.value,
            )
        )
        or 0
    )
    if in_progress:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"{in_progress} candidate(s) are still writing. Close the examination before "
                "releasing results."
            ),
        )
    exam.results_released = True
    exam.grading_scale = normalize_scale(exam.grading_scale)
    results = db.scalars(
        select(ExaminationResult)
        .join(
            ExaminationAttempt,
            ExaminationAttempt.id == ExaminationResult.attempt_id,
        )
        .where(ExaminationAttempt.examination_id == exam.id)
    ).all()
    for result in results:
        result.grade = grade_for_percentage(result.percentage, exam.grading_scale)
        result.passed = result.percentage >= exam.pass_mark_percentage
    write_audit(
        db,
        actor_id=lecturer.id,
        action="RESULTS_RELEASED",
        entity_type="examination",
        entity_id=str(exam.id),
        details={"results": len(results)},
        request=request,
    )
    db.commit()
    return ReleaseResultsResponse(
        message=f"Results released to students ({len(results)} result records).",
        results_released=True,
    )


@router.get("/{exam_id}/submissions/export")
def export_submissions(
    exam_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> Response:
    """Download all examination submissions as a document file."""
    finalize_expired_attempts(db)
    exam = _load_exam(db, exam_id)
    doc_bytes = export_exam_submissions_as_doc(db, exam_id)
    from fastapi.responses import Response as FastAPIResponse
    return FastAPIResponse(
        content=doc_bytes,
        media_type="application/msword",
        headers={
            "Content-Disposition": f'attachment; filename="exam_submissions_{exam.id}.doc"'
        },
    )


@router.delete("/{exam_id}")
def delete_examination(
    exam_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    exam = _load_exam(db, exam_id)
    if _attempt_count(db, exam_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Examinations with candidate attempts cannot be deleted",
        )
    db.delete(exam)
    write_audit(
        db,
        actor_id=lecturer.id,
        action="EXAMINATION_DELETED",
        entity_type="examination",
        entity_id=str(exam_id),
        request=request,
    )
    db.commit()
    return {"message": "Examination deleted"}


class GeneratePinsRequest(BaseModel):
    registrations: list[str] = Field(min_length=1, max_length=500)


@router.post("/{exam_id}/candidate-pins/generate")
def generate_candidate_pins(
    exam_id: uuid.UUID,
    payload: GeneratePinsRequest,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    """Issue (or replace) per-candidate exam PINs. Plaintext PINs are returned
    once here for the lecturer to distribute; only hashes are stored."""
    exam = _load_exam(db, exam_id)
    pins: list[dict] = []
    seen: set[str] = set()
    for raw in payload.registrations:
        reg = (raw or "").strip().upper()
        if not reg or len(reg) > 50 or reg in seen:
            continue
        seen.add(reg)
        pin = f"{secrets.randbelow(100_000_000):08d}"
        row = db.scalar(
            select(CandidatePin).where(
                CandidatePin.examination_id == exam.id,
                CandidatePin.registration_number == reg,
            )
        )
        if row is None:
            db.add(CandidatePin(examination_id=exam.id, registration_number=reg, pin_hash=hash_password(pin)))
        else:
            row.pin_hash = hash_password(pin)
        pins.append({"registration_number": reg, "pin": pin})
    db.flush()
    write_audit(
        db,
        actor_id=lecturer.id,
        action="CANDIDATE_PINS_GENERATED",
        entity_type="examination",
        entity_id=str(exam.id),
        details={"count": len(pins)},
        request=request,
    )
    db.commit()
    return {"pins": pins, "count": len(pins)}


@router.get("/{exam_id}/candidate-pins")
def list_candidate_pins(
    exam_id: uuid.UUID,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> dict:
    exam = _load_exam(db, exam_id)
    regs = db.scalars(
        select(CandidatePin.registration_number)
        .where(CandidatePin.examination_id == exam.id)
        .order_by(CandidatePin.registration_number)
    ).all()
    return {"registrations": regs, "count": len(regs)}


@router.delete("/{exam_id}/candidate-pins")
def delete_candidate_pins(
    exam_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    exam = _load_exam(db, exam_id)
    deleted = db.execute(
        CandidatePin.__table__.delete().where(CandidatePin.examination_id == exam.id)
    ).rowcount or 0
    write_audit(
        db,
        actor_id=lecturer.id,
        action="CANDIDATE_PINS_DELETED",
        entity_type="examination",
        entity_id=str(exam.id),
        details={"deleted": deleted},
        request=request,
    )
    db.commit()
    return {"deleted": deleted}


@router.post("/{exam_id}/exam-pin/generate")
def generate_exam_pin(
    exam_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    """Set (or replace) the whole-exam PIN shared by all candidates.

    The plaintext PIN is returned once for the lecturer to announce/write
    down; only its argon2 hash is stored. Per-candidate PINs, when present
    for an exam, take precedence over the shared exam PIN."""
    exam = _load_exam(db, exam_id)
    pin = f"{secrets.randbelow(100_000_000):08d}"
    exam.exam_pin_hash = hash_password(pin)
    write_audit(
        db,
        actor_id=lecturer.id,
        action="EXAM_PIN_SET",
        entity_type="examination",
        entity_id=str(exam.id),
        details={"exam_id": str(exam.id)},
        request=request,
    )
    db.commit()
    return {"pin": pin, "exam_id": str(exam.id)}


@router.get("/{exam_id}/exam-pin")
def exam_pin_status(
    exam_id: uuid.UUID,
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> dict:
    exam = _load_exam(db, exam_id)
    per_candidate = (
        db.scalar(
            select(func.count(CandidatePin.id)).where(CandidatePin.examination_id == exam.id)
        )
        or 0
    )
    return {"configured": bool(exam.exam_pin_hash), "per_candidate_pins": per_candidate}


@router.delete("/{exam_id}/exam-pin")
def delete_exam_pin(
    exam_id: uuid.UUID,
    request: Request,
    db: Session = Depends(get_db),
    lecturer: User = Depends(require_lecturer),
) -> dict:
    """Remove the whole-exam PIN (candidates then need per-candidate PINs if
    configured, otherwise name + registration number only)."""
    exam = _load_exam(db, exam_id)
    exam.exam_pin_hash = None
    write_audit(
        db,
        actor_id=lecturer.id,
        action="EXAM_PIN_CLEARED",
        entity_type="examination",
        entity_id=str(exam.id),
        details={"exam_id": str(exam.id)},
        request=request,
    )
    db.commit()
    return {"cleared": True}


from fastapi.responses import FileResponse, Response
