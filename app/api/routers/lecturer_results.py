from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import require_lecturer
from app.core.database import get_db
from app.models import (
    Examination,
    ExaminationAttempt,
    ExaminationResult,
    ExaminationViolation,
    StudentProfile,
    User,
    UserRole,
)
from app.schemas.lecturer import ResultsResponse, ResultsSummary, ResultRow
from app.services.exam_results import finalize_expired_attempts
from app.services.export import (
    build_csv,
    build_docx,
    build_pdf,
    build_xlsx,
    export_filename,
)
from app.services.lecturer_views import exam_to_out
from app.utils.time import ensure_utc

router = APIRouter(prefix="/lecturer", tags=["Results"])

def exam_attempt_name(attempt: ExaminationAttempt) -> str:
    return attempt.candidate_full_name or "Candidate"


SEVERITY_RANK = {"low": 1, "medium": 2, "high": 3}


def _choose_exam(db: Session, exam_id: Optional[uuid.UUID]) -> Optional[Examination]:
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


def _violation_counts(db: Session, exam_id: uuid.UUID) -> dict[uuid.UUID, int]:
    rows = db.execute(
        select(
            ExaminationViolation.attempt_id,
            func.count(ExaminationViolation.id),
        )
        .where(ExaminationViolation.examination_id == exam_id)
        .group_by(ExaminationViolation.attempt_id)
    ).all()
    return {row[0]: row[1] for row in rows}


def _collect_results(
    db: Session,
    exam: Examination,
    *,
    search: Optional[str] = None,
    programme: Optional[str] = None,
    grade: Optional[str] = None,
    sort: str = "score_desc",
) -> tuple[list[ResultRow], ResultsSummary]:
    query = (
        select(ExaminationResult, ExaminationAttempt, User, StudentProfile)
        .join(ExaminationAttempt, ExaminationResult.attempt_id == ExaminationAttempt.id)
        .outerjoin(User, ExaminationAttempt.student_id == User.id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .where(ExaminationAttempt.examination_id == exam.id)
    )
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
    if programme:
        query = query.where(StudentProfile.programme == programme)
    if grade:
        query = query.where(ExaminationResult.grade == grade.upper())
    if sort == "score_asc":
        query = query.order_by(ExaminationResult.score.asc(), User.full_name.asc())
    elif sort == "submitted_asc":
        query = query.order_by(ExaminationResult.submitted_at.asc())
    elif sort == "submitted_desc":
        query = query.order_by(ExaminationResult.submitted_at.desc())
    elif sort == "name_asc":
        query = query.order_by(User.full_name.asc())
    else:
        query = query.order_by(ExaminationResult.score.desc(), User.full_name.asc())
    records = db.execute(query).all()
    counts = _violation_counts(db, exam.id)
    rows: list[ResultRow] = []
    for index, (result, attempt, student, profile) in enumerate(records, start=1):
        owner_name = attempt.candidate_full_name or (student.full_name if student else "Unknown student")
        owner_registration = attempt.candidate_registration_number or (student.registration_number if student else None)
        owner_programme = profile.programme if profile else None
        rows.append(
            ResultRow(
                no=index,
                attempt_id=attempt.id,
                student_id=attempt.student_id or attempt.id,
                student_name=owner_name,
                registration_number=owner_registration,
                programme=owner_programme,
                score=result.score,
                total_marks=result.total_marks,
                percentage=result.percentage,
                grade=result.grade,
                passed=result.passed,
                status=attempt.status,
                submitted_at=ensure_utc(result.submitted_at),
                time_spent_seconds=result.time_spent_seconds,
                violations=counts.get(attempt.id, 0),
            )
        )
    total_students = (
        db.scalar(select(func.count(User.id)).where(User.role == UserRole.STUDENT.value)) or 0
    )
    percentages = [row.percentage for row in rows]
    summary = ResultsSummary(
        total_students=total_students,
        sat=len(rows),
        passed=sum(1 for row in rows if row.passed),
        failed=sum(1 for row in rows if not row.passed),
        average_score=round(sum(percentages) / len(percentages), 2) if percentages else None,
        highest_score=max((row.score for row in rows), default=None),
        lowest_score=min((row.score for row in rows), default=None),
    )
    return rows, summary


@router.get("/results", response_model=ResultsResponse)
def results(
    examination_id: Optional[uuid.UUID] = None,
    search: Optional[str] = Query(default=None, max_length=200),
    programme: Optional[str] = None,
    grade: Optional[str] = None,
    sort: str = Query(default="score_desc", pattern="^(score_desc|score_asc|submitted_desc|submitted_asc|name_asc)$"),
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> ResultsResponse:
    finalize_expired_attempts(db)
    exam = _choose_exam(db, examination_id)
    if exam is None:
        return ResultsResponse(
            results=[],
            summary=ResultsSummary(
                total_students=0, sat=0, passed=0, failed=0,
                average_score=None, highest_score=None, lowest_score=None,
            ),
            examination=None,
        )
    rows, summary = _collect_results(
        db, exam, search=search, programme=programme, grade=grade, sort=sort
    )
    return ResultsResponse(
        results=rows, summary=summary, examination=exam_to_out(db, exam)
    )


def _violation_export_rows(
    db: Session, exam_id: uuid.UUID, attempt_ids: Optional[set[uuid.UUID]] = None
) -> list[dict]:
    query = (
        select(
            ExaminationViolation,
            User,
            ExaminationAttempt,
        )
        .outerjoin(User, ExaminationViolation.student_id == User.id)
        .join(ExaminationAttempt, ExaminationViolation.attempt_id == ExaminationAttempt.id)
        .where(ExaminationViolation.examination_id == exam_id)
    )
    if attempt_ids is not None:
        query = query.where(ExaminationViolation.attempt_id.in_(attempt_ids))
    records = db.execute(query).all()
    grouped: dict[tuple[uuid.UUID, str], list[tuple]] = {}
    for violation, student, attempt in records:
        grouped.setdefault((violation.attempt_id, violation.violation_type), []).append(
            (violation, student, attempt)
        )
    rows = []
    for (attempt_id, violation_type), items in grouped.items():
        violations = [item[0] for item in items]
        student = items[0][1]
        attempts = items[0][2]
        latest = max(violations, key=lambda item: ensure_utc(item.occurred_at))
        rows.append(
            {
                "student_name": (student.full_name if student else None) or attempts.candidate_full_name or "Candidate",
                "registration_number": (student.registration_number if student else None) or attempts.candidate_registration_number,
                "violation_type": violation_type,
                "severity": max(
                    violations, key=lambda item: SEVERITY_RANK.get(item.severity, 0)
                ).severity,
                "occurrences": len(violations),
                "first_occurrence": min(
                    ensure_utc(item.occurred_at) for item in violations
                ).strftime("%Y-%m-%d %H:%M:%S UTC"),
                "last_occurrence": max(
                    ensure_utc(item.occurred_at) for item in violations
                ).strftime("%Y-%m-%d %H:%M:%S UTC"),
                "review_status": latest.review_status,
                "examination_status": attempts.status,
            }
        )
    rows.sort(key=lambda row: row["last_occurrence"], reverse=True)
    return rows


def _build_export_response(export_format: str, common: dict, filename_stem: str) -> Response:
    if export_format == "csv":
        return Response(
            content=build_csv(**common),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename_stem}.csv"'},
        )
    if export_format == "pdf":
        return Response(
            content=build_pdf(**common),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{filename_stem}.pdf"'},
        )
    if export_format == "docx":
        return Response(
            content=build_docx(**common),
            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            headers={"Content-Disposition": f'attachment; filename="{filename_stem}.docx"'},
        )
    return Response(
        content=build_xlsx(**common),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename_stem}.xlsx"'},
    )


@router.get("/results/export")
def export_results(
    format: str = Query(default="xlsx", pattern="^(xlsx|csv|docx|pdf)$"),
    examination_id: Optional[uuid.UUID] = None,
    search: Optional[str] = Query(default=None, max_length=200),
    programme: Optional[str] = None,
    grade: Optional[str] = None,
    sort: str = Query(default="score_desc", pattern="^(score_desc|score_asc|submitted_desc|submitted_asc|name_asc)$"),
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> Response:
    finalize_expired_attempts(db)
    exam = _choose_exam(db, examination_id)
    if exam is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No examination found")
    rows, summary = _collect_results(
        db, exam, search=search, programme=programme, grade=grade, sort=sort
    )
    row_dicts = [
        {
            **row.model_dump(),
            "submitted_at": row.submitted_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
        }
        for row in rows
    ]
    violation_rows = _violation_export_rows(
        db, exam.id, {row.attempt_id for row in rows}
    )
    course = exam.course
    common = dict(
        rows=row_dicts,
        violations=violation_rows,
        summary=summary.model_dump(),
        course_code=course.code,
        course_title=course.title,
        academic_year=exam.academic_year,
        semester=exam.semester,
        lecturer=exam.creator.full_name if exam.creator else "Waliaro M. Apollo",
    )
    return _build_export_response(format, common, export_filename("csv")[:-4])


@router.get("/results/{attempt_id}/download")
def download_individual_result(
    attempt_id: uuid.UUID,
    format: str = Query(default="xlsx", pattern="^(xlsx|csv|docx|pdf)$"),
    db: Session = Depends(get_db),
    _lecturer: User = Depends(require_lecturer),
) -> Response:
    result = db.scalar(
        select(ExaminationResult)
        .where(ExaminationResult.attempt_id == attempt_id)
        .options(
            selectinload(ExaminationResult.attempt)
            .selectinload(ExaminationAttempt.examination)
            .selectinload(Examination.course),
            selectinload(ExaminationResult.attempt)
            .selectinload(ExaminationAttempt.examination)
            .selectinload(Examination.creator),
            selectinload(ExaminationResult.attempt).selectinload(ExaminationAttempt.student),
        )
    )
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Result not found")
    exam = result.attempt.examination
    student = result.attempt.student
    profile = student.student_profile if student else None
    violations = _violation_export_rows(db, exam.id, {attempt_id})
    row = {
        "no": 1,
        "attempt_id": attempt_id,
        "student_id": student.id if student else attempt_id,
        "student_name": (student.full_name if student else None) or result.attempt.candidate_full_name or "Candidate",
        "registration_number": (student.registration_number if student else None) or result.attempt.candidate_registration_number,
        "programme": profile.programme if profile else None,
        "score": result.score,
        "total_marks": result.total_marks,
        "percentage": result.percentage,
        "grade": result.grade,
        "passed": result.passed,
        "status": result.attempt.status,
        "submitted_at": ensure_utc(result.submitted_at).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "time_spent_seconds": result.time_spent_seconds,
        "violations": sum(item["occurrences"] for item in violations),
    }
    summary = {
        "total_students": 1,
        "sat": 1,
        "passed": 1 if result.passed else 0,
        "failed": 0 if result.passed else 1,
        "average_score": result.percentage,
        "highest_score": result.score,
        "lowest_score": result.score,
    }
    common = dict(
        rows=[row],
        violations=violations,
        summary=summary,
        course_code=exam.course.code,
        course_title=exam.course.title,
        academic_year=exam.academic_year,
        semester=exam.semester,
        lecturer=exam.creator.full_name if exam.creator else "Waliaro M. Apollo",
    )
    stem = f"MMUST_RESULT_{(student.registration_number if student else None) or result.attempt.candidate_registration_number or attempt_id}"
    return _build_export_response(format, common, stem)
